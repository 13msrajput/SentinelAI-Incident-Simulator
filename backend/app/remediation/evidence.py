"""Use measurements to form a hypothesis before consulting any simulator control state."""

from collections import defaultdict
from time import time
from uuid import UUID

from sqlalchemy import Connection, text

from app.detection.online import Prediction
from app.identity.access import Access
from app.incidents.evidence import FRESH_SECONDS
from app.incidents.models import Incident
from app.incidents.store import capture, detail
from app.knowledge.library import TEMPLATE_INDEX, TEMPLATES
from app.remediation.models import REVIEW_SECONDS, WINDOWS, Outcome, Proposal, Record, Sample
from app.telemetry.catalog import DEPENDENCIES, UNITS
from app.telemetry.models import Run
from app.telemetry.simulator import CADENCE, MAX_STEPS, TICK_EVENTS
from app.telemetry.storage import GLOBAL_LIMIT, remaining_events, total_events

# Distinctive signatures only. A high score or slow request alone is ambiguous.
RULES = {
    "database": ("database_pool_exhaustion", "Database pool pressure"),
    "product": ("memory_pressure", "Product memory pressure"),
    "checkout": ("cpu_saturation", "Checkout CPU saturation"),
    "gateway": ("traffic_spike", "Elevated gateway demand"),
}


def room(db: Connection, wid: UUID, run: Run, needed: int) -> str:
    if run.step + needed > MAX_STEPS:
        return "Too few intervals remain in this run for recovery verification."
    if needed * TICK_EVENTS > remaining_events(db, wid) or (
        total_events(db) + needed * TICK_EVENTS > GLOBAL_LIMIT
    ):
        return "Telemetry capacity cannot accommodate the recovery window. Use a fresh demo."
    return ""


def samples(db: Connection, wid: UUID, run: Run, count: int) -> dict[tuple[int, str], Sample]:
    end = run.started + CADENCE * run.step
    start = end - CADENCE * (count - 1)
    fields: dict[tuple[int, str], dict[str, float]] = defaultdict(dict)
    sources: dict[tuple[int, str], dict[str, str]] = defaultdict(dict)
    health: dict[tuple[int, str], str] = {}
    received: dict[tuple[int, str], int] = {}
    scores: dict[tuple[int, str], Prediction] = {}
    rows = db.execute(
        text(
            "SELECT t.service_id,t.occurred_us,t.event_id,t.received_at,t.type,t.metric,"
            "t.value,t.message,d.document FROM telemetry_events t LEFT JOIN detection_points d "
            "ON d.workspace_id=t.workspace_id AND d.run_id=t.run_id AND d.event_id=t.event_id "
            "AND d.service_id=t.service_id WHERE t.workspace_id=:w AND t.run_id=:r "
            "AND t.environment_id='commerce' AND t.type IN ('health','metric') "
            "AND t.occurred_us BETWEEN :a AND :b LIMIT 240"
        ),
        dict(w=str(wid), r=str(run.id), a=start * 1000000, b=end * 1000000),
    )
    for row in rows:
        at = row.occurred_us // 1000000
        key = (at, row.service_id)
        name = row.metric if row.type == "metric" else "health"
        if name in sources[key] or row.occurred_us % 1000000:
            return {}
        sources[key][name] = row.event_id
        if key in received and received[key] != row.received_at:
            return {}
        received[key] = row.received_at
        if name == "health":
            health[key] = row.message
        else:
            fields[key][name] = row.value
        if row.document:
            scores[key] = Prediction.model_validate_json(row.document)
    result = {}
    for key, x in fields.items():
        at, service = key
        required = set(UNITS) if service == "database" else set(UNITS) - {"pool_utilization"}
        d = scores.get(key)
        if (
            set(x) != required
            or key not in health
            or x["request_count"] <= 0
            or not d
            or d.status != "scored"
            or d.score is None
            or d.threshold is None
            or d.at != at
            or d.service_id != service
            or str(d.event_id) != sources[key]["latency_mean"]
        ):
            continue
        result[key] = Sample(
            at=at,
            received=received[key],
            service=service,
            latency_ms=x["latency_mean"],
            errors_pct=100 * x["error_count"] / x["request_count"],
            requests_s=x["request_count"] / CADENCE,
            cpu_pct=x["cpu_utilization"],
            memory_pct=x["memory_utilization"],
            pool_pct=x.get("pool_utilization"),
            score=d.score,
            threshold=d.threshold,
            health=health[key],
            sources=sources[key],
        )
    return result


def matches(s: Sample, pattern: str) -> bool:
    match s.service:
        case "database":
            return (s.pool_pct or 0) >= 90
        case "product":
            return s.memory_pct >= 90
        case "checkout":
            return s.cpu_pct >= 90
        case "gateway":
            return pattern == "steady" and s.requests_s > 11
    return False


def recommend(a: Access, w: UUID, i: Incident, run: Run) -> tuple[Proposal | None, str]:
    if i.status in {"resolved", "closed"}:
        return None, "This incident is no longer active."
    if run.state != "running":
        return None, "A running source is required. Resume a paused run in Monitoring."
    now = time()
    at = run.started + run.step * CADENCE
    points = samples(a.db, w, run, 1)
    if len(points) != len(DEPENDENCIES):
        return None, "Incomplete telemetry or missing detector results for this interval."
    if any(not 0 <= now - s.received <= REVIEW_SECONDS for s in points.values()):
        return None, "Evidence expired. Collect a fresh interval in Monitoring and review again."
    candidates = [s for s in points.values() if matches(s, run.pattern)]
    if len(candidates) != 1:
        return None, "No unique supported pressure signature. Review the measurements manually."
    s = candidates[0]
    target = s.service
    evidence = capture(a, w, i)
    group = evidence.group
    if (
        not group
        or not group.candidates
        or group.state != "ranked"
        or group.last != at
        or group.recovered
        or group.candidates[0].service != target
        or group.candidates[0].missing
        or group.candidates[0].conflict
        or s.health != "degraded"
        or s.errors_pct < 5
        or s.latency_ms < 100
        or s.score < s.threshold
        or not evidence.topology_revision
    ):
        return None, "The live incident, dependency evidence and pressure signature do not agree."
    # Confirm the present trace even if the best exemplar is from a prior interval.
    linked = a.db.execute(
        text(
            "SELECT m.trace_id,l.event_id AS log_id,s.event_id AS span_id FROM telemetry_events m "
            "JOIN telemetry_events l ON l.workspace_id=m.workspace_id AND l.run_id=m.run_id "
            "AND l.service_id=m.service_id AND l.trace_id=m.trace_id AND l.span_id=m.span_id "
            "JOIN telemetry_events s ON s.workspace_id=m.workspace_id AND s.run_id=m.run_id "
            "AND s.service_id=m.service_id AND s.trace_id=m.trace_id AND s.span_id=m.span_id "
            "WHERE m.workspace_id=:w AND m.run_id=:r AND m.event_id=:id AND m.service_id=:service "
            "AND m.environment_id='commerce' AND l.environment_id='commerce' "
            "AND s.environment_id='commerce' AND l.type='log' AND l.severity='error' "
            "AND s.type='span' AND s.span_status='error' AND l.received_at=m.received_at "
            "AND s.received_at=m.received_at LIMIT 2"
        ),
        dict(w=str(w), r=str(run.id), id=s.sources["latency_mean"], service=target),
    ).all()
    if len(linked) != 1 or not evidence.model_version:
        return None, "The current error log, failed span or detector attribution is missing."
    case = detail(a, w, i)
    if not case.snapshot_revision or not case.latest_snapshot or not case.latest_snapshot.group:
        return None, "No incident snapshot is available."
    if case.assessment and (
        case.assessment.payload.get("decision") != "accepted"
        or case.assessment.payload.get("service") != target
    ):
        return None, "Operator assessment conflicts with the hypothesis or remains uncertain."
    fault, hypothesis = RULES[target]
    guide = next(
        (
            h
            for key, items in TEMPLATE_INDEX.items()
            if fault in TEMPLATES[key].document.tags
            for h in items
            if "recovery" in h.section.lower()
        ),
        None,
    )
    if not guide:
        return None, "The reviewed simulator procedure is unavailable."
    affected = sorted(
        set(group.services) | {p.service for p in points.values() if p.health == "degraded"}
    )
    if not set(affected) <= ({target} | set(evidence.potential_paths)):
        return None, "Observed impact extends beyond the candidate's dependency paths."
    # Control metadata is an interlock only. It never supplies a missing symptom.
    if (
        not run.fault
        or run.fault.origin != target
        or run.fault.scenario != fault
        or run.fault.start_step + run.fault.duration <= run.step + 1
        or run.started + run.fault.start_step * CADENCE > group.opened
    ):
        return None, "No matching, continuing simulator fault. Check for natural recovery."
    path = max(evidence.potential_paths.values(), key=len, default=[target])
    plan = Proposal.model_validate(
        dict(
            workspace=str(w),
            incident=i.id,
            reference=i.reference,
            incident_revision=i.revision,
            run=str(run.id),
            run_version=run.version,
            step=run.step,
            target=target,
            hypothesis=hypothesis,
            guide=guide.citation,
            excerpt=guide.excerpt,
            topology=evidence.topology_revision,
            snapshot=case.snapshot_revision,
            symptom=group.candidates[0].signal.event_id,
            log_id=linked[0].log_id,
            span_id=linked[0].span_id,
            trace=linked[0].trace_id,
            detector=evidence.model_version,
            path=path,
            affected=affected,
            before=s,
        )
    )
    if target == "gateway":
        plan.verification += " Steady gateway demand must return to at most 11 requests/s."
    return plan, room(a.db, w, run, WINDOWS)


def healthy(s: Sample, pattern: str) -> bool:
    return (
        s.health == "healthy"
        and s.score < s.threshold
        and s.latency_ms < 100
        and s.errors_pct < 5
        and s.requests_s > 0
        and max(s.cpu_pct, s.memory_pct, s.pool_pct or 0) < 80
        and not matches(s, pattern)
    )


def verify(a: Access, w: UUID, i: Incident, run: Run | None, rec: Record) -> Outcome:
    plan = rec.proposal

    def unavailable(reason: str) -> Outcome:
        return Outcome(status="unavailable", reason=reason)

    if not run or str(run.id) != plan.run:
        return unavailable("Original run unavailable.")
    receipt = rec.history[-1]
    if time() >= rec.expires:
        return unavailable("Verification timed out. Inspect current health separately.")
    n = run.step - plan.step
    if (
        receipt.state != "verifying"
        or receipt.facts.effect_version != plan.run_version + 1
        or n < 1
        or run.version != plan.run_version + n
        or run.fault
    ):
        return unavailable("Simulator controls changed. Review the new run state.")
    count = min(WINDOWS, n)
    points = samples(a.db, w, run, count)
    ticks = [run.started + (run.step - index) * CADENCE for index in reversed(range(count))]
    if len(points) != count * len(DEPENDENCIES) or any(
        (at, service) not in points for at in ticks for service in DEPENDENCIES
    ):
        return unavailable("Incomplete post-action measurements.")
    started = rec.history[-2].recorded_us // 1000000
    now = time()
    if any(
        s.received < started or not 0 <= now - s.received <= FRESH_SECONDS or s.at <= plan.before.at
        for s in points.values()
    ):
        return unavailable("Stale or historical measurements cannot establish recovery.")
    target = [points[at, plan.target] for at in ticks]
    bad = [
        name
        for name in plan.affected
        if any(not healthy(points[at, name], run.pattern) for at in ticks)
    ]
    out = Outcome(
        status="pending",
        reason="Waiting for fresh intervals.",
        count=count,
        samples=target,
        failed_services=bad,
    )
    out.health_sources = {
        name: [points[t, name].sources["health"] for t in ticks] for name in plan.affected
    }
    if count < WINDOWS:
        problem = room(a.db, w, run, WINDOWS - count)
        if problem or run.state != "running":
            return unavailable(problem or "Run halted before all intervals arrived.")
        return out
    if not bad and capture(a, w, i).recovery == "verified":
        out.status = "verified"
        out.reason = "All intervals passed. Incident resolution requires a separate decision."
    elif len(bad) < len(plan.affected) or any(healthy(s, run.pattern) for s in target):
        out.status = "partial"
        out.reason = "Some signals improved. Full recovery criteria were not met."
    else:
        out.status = "not_verified"
        out.reason = "The target remains outside recovery thresholds."
    return out
