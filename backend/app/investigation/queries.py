from time import time
from uuid import UUID

from fastapi import HTTPException
from pydantic import Field
from sqlalchemy import Connection, text

from app.detection.online import Prediction
from app.investigation.correlation import VERSION, Group, Signal
from app.investigation.graph import Edge, Graph, build_graph
from app.telemetry.catalog import DEPENDENCIES
from app.telemetry.models import Filters, Model
from app.telemetry.queries import Params, selection, window_end
from app.telemetry.storage import services


class Window(Filters):
    until_us: int | None = Field(default=None, gt=0, le=253402300799000000)


class Investigation(Model):
    graph: Graph
    groups: list[Group]
    group_count: int
    version: str = VERSION


def bounds(db: Connection, wid: UUID, f: Window) -> tuple[str, Params]:
    if f.run_id and (
        f.environment_id != "commerce"
        or not db.scalar(
            text("SELECT 1 FROM simulation_runs WHERE workspace_id=:w AND id=:r"),
            {"w": str(wid), "r": str(f.run_id)},
        )
    ):
        raise HTTPException(404)
    if f.environment_id == "commerce" and not f.run_id:
        # No run selected yet. Never mix observations from independent runs.
        return "1=0", {"lo": 0, "hi": 0, "w": str(wid), "env": f.environment_id}
    if f.until_us is not None:
        if not (time() - 7 * 86400) * 1e6 < f.until_us <= (time() + 610) * 1e6:
            raise HTTPException(422)
        end = f.until_us
    elif f.run_id:
        end = (
            int(
                db.scalar(
                    text(
                        "SELECT max(occurred_us) FROM telemetry_events "
                        "WHERE workspace_id=:w AND environment_id=:env AND run_id=:r"
                    ),
                    {"w": str(wid), "env": f.environment_id, "r": str(f.run_id)},
                )
                or time() * 1e6
            )
            + 1
        )
    else:
        end = window_end(db, wid, f)
    return selection(wid, f.model_copy(update={"service_id": None}), end)


def topology(db: Connection, f: Window, scope: str, args: Params) -> Graph:
    # Parent lookup includes tenant, environment and trace identity. Orphans never create edges.
    rows = db.execute(
        text(
            "WITH child AS (SELECT * FROM telemetry_events WHERE " + scope + " AND type='span') "
            "SELECT p.service_id AS caller,c.service_id AS dependency,count(*) AS samples,"
            "sum(CASE WHEN c.span_status='error' THEN 1 ELSE 0 END) AS errors,"
            "avg(c.span_us)/1000.0 AS mean_ms,min(c.occurred_us) AS first_us,"
            "max(c.occurred_us) AS last_us FROM child c JOIN telemetry_events p "
            "ON p.workspace_id=c.workspace_id AND p.environment_id=c.environment_id "
            "AND p.trace_id=c.trace_id AND p.span_id=c.span_parent AND p.type='span' "
            "AND (p.run_id=c.run_id OR (p.run_id IS NULL AND c.run_id IS NULL)) "
            "AND p.occurred_us>=:retained AND p.occurred_us<:hi "
            "WHERE p.service_id!=c.service_id GROUP BY p.service_id,c.service_id"
        ),
        {**args, "retained": int((time() - 86400 * 7) * 1e6)},
    ).mappings()
    health = {
        r.service_id: (r.message, r.occurred_us)
        for r in db.execute(
            text(
                "SELECT service_id,message,occurred_us FROM (SELECT service_id,message,occurred_us,"
                "row_number() OVER (PARTITION BY service_id "
                "ORDER BY occurred_us DESC,event_id DESC) n "
                "FROM telemetry_events WHERE " + scope + " AND type='health') h WHERE n=1"
            ),
            args,
        )
    }
    return build_graph(
        DEPENDENCIES if f.environment_id == "commerce" else {},
        health,
        [Edge.model_validate(r) for r in rows],
        services(f.environment_id),
        int(str(args["lo"])),
        int(str(args["hi"])),
    )


def signals(
    db: Connection, wid: UUID, run: UUID, args: Params
) -> tuple[dict[int, list[Signal]], set[int]]:
    result: dict[int, list[Signal]] = {}
    counts: dict[int, int] = {}
    # Read the bounded run once. A correlated ORDER BY per prediction made
    # SQLite rescan the entire time window, even for healthy measurements.
    params = {**args, "w": str(wid), "r": str(run)}
    logs: dict[tuple[str, str], str] = {}
    for log in db.execute(
        text(
            "SELECT trace_id,span_id,event_id FROM telemetry_events "
            "WHERE workspace_id=:w AND environment_id='commerce' AND run_id=:r "
            "AND type='log' AND severity IN ('error','critical') "
            "AND trace_id IS NOT NULL AND span_id IS NOT NULL "
            "AND occurred_us>=:lo AND occurred_us<:hi ORDER BY occurred_us,event_id"
        ),
        params,
    ):
        logs.setdefault((log.trace_id, log.span_id), log.event_id)
    for row in db.execute(
        text(
            "SELECT d.document,m.trace_id,m.span_id,s.span_status "
            "FROM detection_points d JOIN telemetry_events m ON m.workspace_id=d.workspace_id "
            "AND m.event_id=d.event_id LEFT JOIN telemetry_events s "
            "ON s.workspace_id=m.workspace_id AND s.environment_id=m.environment_id "
            "AND s.run_id=:r AND s.trace_id=m.trace_id AND s.span_id=m.span_id "
            "AND s.type='span' AND s.occurred_us BETWEEN :lo AND :hi-1 "
            "WHERE d.workspace_id=:w AND d.run_id=:r AND m.run_id=:r "
            "AND m.environment_id='commerce' "
            "AND m.occurred_us>=:lo AND m.occurred_us<:hi ORDER BY d.at,d.service_id LIMIT 1331"
        ),
        params,
    ):
        p = Prediction.model_validate_json(row.document)
        hits = result.setdefault(p.at, [])
        if p.status == "scored":
            counts[p.at] = counts.get(p.at, 0) + 1
        log_id = logs.get((row.trace_id, row.span_id))
        hit = project(p, row.trace_id, row.span_status == "error", log_id)
        if hit:
            hits.append(hit)
    return result, {at for at, n in counts.items() if n == len(DEPENDENCIES)}


def project(p: Prediction, trace: str | None, error: bool, log_id: str | None) -> Signal | None:
    if p.severity not in {"warning", "critical"} or p.score is None or p.threshold is None:
        return None
    values = {e.feature: e.value for e in p.evidence}
    return Signal(
        service=p.service_id,
        at=p.at,
        event_id=str(p.event_id),
        trace=trace,
        score=p.score,
        threshold=p.threshold,
        error_pct=values["error_pct"],
        latency_ms=values["latency_ms"],
        saturated=max(values["cpu_pct"], values["memory_pct"]) >= 90,
        log_id=log_id,
        span_error=error,
    )
