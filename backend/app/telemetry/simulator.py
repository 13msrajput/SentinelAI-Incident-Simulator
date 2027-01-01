import math
import random
from datetime import UTC, datetime
from time import time
from uuid import UUID, uuid4, uuid5

from fastapi import HTTPException
from sqlalchemy import Connection, text

from app.detection.online import record
from app.prediction.online import capture
from app.telemetry.catalog import DEPENDENCIES, SCENARIOS, UNITS, affected_services
from app.telemetry.models import Batch, Command, Event, Fault, Run, Start
from app.telemetry.storage import ingest

CADENCE = 5
MAX_STEPS = 120
# Five common metrics, health, log and span per service plus database pool.
TICK_EVENTS = 8 * len(DEPENDENCIES) + 1
START_EVENTS = TICK_EVENTS + 1  # First deployment
# One sampled request fans out in parallel. A shared dependency is sampled on one caller path.
PARENTS = {
    "gateway": None,
    "checkout": "gateway",
    "payment": "checkout",
    "database": "payment",
    "inventory": "checkout",
    "notification": "checkout",
    "auth": "gateway",
    "user": "gateway",
    "product": "gateway",
    "cart": "gateway",
    "cache": "cart",
}


def generate(wid: UUID, run: Run) -> Batch:
    rng = random.Random(f"commerce-v1/{run.seed}/{run.step}")
    start = run.started + run.step * CADENCE
    trace = uuid5(run.id, f"trace/{run.step}").hex
    spans = {s: f"{rng.getrandbits(64) or 1:016x}" for s in PARENTS}
    correlation = uuid5(run.id, f"request/{run.step}")
    fault = run.fault
    events: list[Event] = []
    latency: dict[str, float] = {}
    offsets: dict[str, float] = {}
    statuses: dict[str, bool] = {}

    def emit(
        service: str, payload: dict[str, object], severity: str = "info", offset: float = 0
    ) -> None:
        events.append(
            Event.model_validate(
                dict(
                    run_id=run.id,
                    event_id=uuid5(run.id, f"{run.step}/{len(events)}"),
                    workspace_id=wid,
                    environment_id="commerce",
                    service_id=service,
                    occurred_at=datetime.fromtimestamp(start + offset / 1000, UTC),
                    severity=severity,
                    trace_id=trace,
                    span_id=spans[service],
                    correlation_id=correlation,
                    payload=payload,
                )
            )
        )

    for service, parent in PARENTS.items():
        affected = bool(fault and service in fault.affected)
        symptom = (
            fault.symptom if fault and fault.origin == service else "Dependency response delayed"
        )
        scale = 1.0
        if run.pattern == "burst":
            scale = 1.8 if run.step % 6 < 2 else 0.8
        elif run.pattern == "diurnal":
            scale = 1 + 0.35 * math.sin(run.step * math.tau / 24)
        if fault and fault.scenario == "traffic_spike":
            scale *= 2.5
        count = max(1, round(scale * rng.randint(30, 55)))
        errors = rng.randint(0, 1) if rng.random() < 0.1 else 0
        if affected:
            errors = max(2, round(count * rng.uniform(0.12, 0.25)))
        latency[service] = round(rng.uniform(140, 230) if affected else rng.uniform(6, 24), 2)
        offsets[service] = offsets[parent] + 2 if parent else 0
        statuses[service] = affected or errors > 0
        measures = {
            "request_count": float(count),
            "error_count": float(errors),
            "latency_mean": latency[service],
            "cpu_utilization": rng.uniform(15, 48),
            "memory_utilization": rng.uniform(28, 55),
        }
        if service == "database":
            measures["pool_utilization"] = rng.uniform(35, 58)
        if fault and fault.origin == service:
            metric = SCENARIOS[fault.scenario][2]
            if UNITS[metric] == "%":
                measures[metric] = rng.uniform(94, 100)
        for name, value in measures.items():
            emit(
                service,
                {"type": "metric", "name": name, "value": round(value, 2), "unit": UNITS[name]},
            )
        severity = "error" if statuses[service] else "info"
        message = (
            symptom if affected else "Background request failed" if errors else "Request completed"
        )
        emit(service, {"type": "log", "message": message}, severity, offsets[service])
        emit(
            service,
            {"type": "health", "message": "degraded" if affected else "healthy"},
            "warning" if affected else "info",
        )
    # Parent intervals contain every child, including parallel calls.
    for service, parent in reversed(PARENTS.items()):
        duration = latency[service]
        if parent:
            latency[parent] = max(latency[parent], duration + 4)
        emit(
            service,
            {
                "type": "span",
                "operation": service + ".request",
                "duration_ms": duration,
                "parent_span_id": spans[parent] if parent else None,
                "status": "error" if statuses[service] else "ok",
            },
            "error" if statuses[service] else "info",
            offsets[service],
        )
    if (
        run.step == 0
        or fault
        and fault.start_step == run.step
        and fault.scenario == "deployment_regression"
    ):
        emit("checkout", {"type": "deployment", "message": "Checkout release observed"})
    if fault and run.step == fault.start_step:
        emit(fault.origin, {"type": "fault", "message": "Simulator disturbance began"}, "warning")
    return Batch(events=events)


def persist_interval(db: Connection, wid: UUID, run: Run) -> None:
    batch = generate(wid, run)
    receipt = ingest(db, wid, batch, "commerce")
    if receipt.accepted:
        record(db, wid, batch)
        capture(db, wid, batch)


def latest(db: Connection, wid: UUID) -> Run | None:
    row = (
        db.execute(
            text(
                "SELECT * FROM simulation_runs WHERE workspace_id=:w "
                "ORDER BY (state!='stopped') DESC,created_us DESC,id DESC LIMIT 1"
            ),
            {"w": str(wid)},
        )
        .mappings()
        .first()
    )
    return read_run(db, wid, row["id"]) if row else None


def read_run(db: Connection, wid: UUID, rid: str) -> Run:
    params = {"w": str(wid), "r": rid}
    row = (
        db.execute(
            text(
                "SELECT id,started,seed,pattern,step,version,state FROM simulation_runs "
                "WHERE workspace_id=:w AND id=:r"
            ),
            params,
        )
        .mappings()
        .first()
    )
    if not row:
        raise HTTPException(404)
    label = (
        db.execute(
            text(
                "SELECT * FROM simulation_faults WHERE workspace_id=:w AND run_id=:r "
                "AND end_step IS NULL ORDER BY start_step DESC LIMIT 1"
            ),
            params,
        )
        .mappings()
        .first()
    )
    return Run.model_validate({**row, "fault": truth(dict(label)) if label else None})


def truth(row: dict[str, object]) -> Fault:
    origin, symptom, _ = SCENARIOS[str(row["scenario"])]
    return Fault.model_validate(
        {k: row[k] for k in ("scenario", "start_step", "duration", "end_step")}
        | dict(origin=origin, affected=affected_services(origin), symptom=symptom, severity="error")
    )


def start_run(db: Connection, wid: UUID, config: Start) -> Run:
    active = latest(db, wid)
    if active and active.state != "stopped":
        raise HTTPException(409)
    if (
        db.scalar(
            text("SELECT count(*) FROM simulation_runs WHERE workspace_id=:w"), {"w": str(wid)}
        )
        >= 64
    ):
        raise HTTPException(429, headers={"X-Incident-Reason": "simulation_runs"})
    rid = str(uuid4())
    db.execute(
        text(
            "INSERT INTO simulation_runs "
            "(workspace_id,id,seed,pattern,started,created_us,step,state,version,last_tick) "
            "VALUES (:w,:r,:seed,:pattern,:now,:us,0,'running',1,:now)"
        ),
        {
            "w": str(wid),
            "r": rid,
            "now": int(time()),
            "us": int(time() * 1e6),
            **config.model_dump(),
        },
    )
    run = read_run(db, wid, rid)
    persist_interval(db, wid, run)
    return run


def control(db: Connection, wid: UUID, rid: UUID, cmd: Command) -> Run:
    run = read_run(db, wid, str(rid))
    if run.version != cmd.version:
        raise HTTPException(412)
    action = cmd.action
    if action == "reset" and run.state == "stopped":
        return start_run(db, wid, Start.model_validate({"seed": run.seed, "pattern": run.pattern}))
    if run.state == "stopped" or (
        run.state == "paused" and action not in {"resume", "stop", "reset"}
    ):
        raise HTTPException(409)
    if action == "resume" and run.state != "paused":
        raise HTTPException(409)
    params = {"w": str(wid), "r": str(rid), "next": run.step + 1, "now": int(time())}
    where = " WHERE workspace_id=:w AND id=:r"
    state = run.state
    advance = action in {"fault", "restore", "tick"}
    if (
        action == "tick"
        and db.scalar(text("SELECT last_tick FROM simulation_runs" + where), params)
        > int(time()) - CADENCE
    ):
        return run
    if action == "fault":
        if cmd.scenario not in SCENARIOS or run.fault or run.step + 1 >= MAX_STEPS:
            raise HTTPException(409)
        db.execute(
            text(
                "INSERT INTO simulation_faults "
                "(workspace_id,run_id,start_step,scenario,duration) "
                "VALUES (:w,:r,:next,:scenario,:duration)"
            ),
            {**params, "scenario": cmd.scenario, "duration": cmd.duration},
        )
    if action == "restore" and not run.fault:
        raise HTTPException(409)
    if run.fault and (
        action in {"restore", "stop", "reset"}
        or advance
        and run.step + 1 >= min(MAX_STEPS, run.fault.start_step + run.fault.duration)
    ):
        db.execute(
            text(
                "UPDATE simulation_faults SET end_step=:next WHERE workspace_id=:w "
                "AND run_id=:r AND end_step IS NULL"
            ),
            params,
        )
    if action in {"stop", "reset"} or advance and run.step + 1 >= MAX_STEPS:
        state = "stopped"
    elif action == "pause":
        state = "paused"
    elif action == "resume":
        state = "running"
    db.execute(
        text(
            "UPDATE simulation_runs SET state=:state,version=version+1,step=:step,"
            "last_tick=:now" + where
        ),
        {**params, "state": state, "step": run.step + int(advance)},
    )
    run = read_run(db, wid, str(rid))
    if advance:
        persist_interval(db, wid, run)
    if action == "reset":
        return start_run(db, wid, Start.model_validate({"seed": run.seed, "pattern": run.pattern}))
    return run
