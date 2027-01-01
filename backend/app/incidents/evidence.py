from dataclasses import dataclass
from hashlib import sha256
from time import time
from uuid import UUID

from sqlalchemy import Connection, text

from app.detection.features import SCHEMA
from app.detection.online import Prediction
from app.incidents.models import RecoverySample, Snapshot
from app.investigation.correlation import VERSION, Group, correlate
from app.investigation.graph import Graph, reverse_paths
from app.investigation.queries import Window, bounds, signals, topology

FRESH_SECONDS = 30


@dataclass
class RunEvidence:
    graph: Graph
    groups: list[Group]
    latest_receipt: int | None
    complete: set[int]
    recent_anomalies: set[str]


def inspect(db: Connection, wid: UUID, run: UUID) -> RunEvidence:
    # The simulator's maximum span is 605 seconds. A fixed full-run window keeps
    # the opening evidence key independent of the operator's display filters.
    f = Window(run_id=run, minutes=15)
    scope, args = bounds(db, wid, f)
    graph = topology(db, f, scope, args)
    frames, complete = signals(db, wid, run, args)
    receipt = db.scalar(
        text("SELECT MAX(received_at) FROM telemetry_events WHERE " + scope + " AND type='health'"),
        args,
    )
    latest = max(complete, default=0)
    recent_anomalies = {
        hit.service for tick in (latest - 5, latest) for hit in frames.get(tick, [])
    }
    return RunEvidence(
        graph, correlate(frames, graph.edges, complete), receipt, complete, recent_anomalies
    )


def snapshot(
    db: Connection, wid: UUID, run: UUID, data: RunEvidence, group: Group | None
) -> Snapshot:
    graph = data.graph
    states = {n.service: n.state for n in graph.nodes}
    end_tick = max(data.complete, default=0)
    recovery: str = "unavailable"
    versions: set[str] = set()
    spans: dict[str, str] = {}
    healthy_samples: list[RecoverySample] = []
    if group:
        recovery = "incomplete"
        for candidate in group.candidates:
            row = db.execute(
                text(
                    "SELECT d.document,t.span_id FROM detection_points d JOIN telemetry_events t "
                    "ON t.workspace_id=d.workspace_id AND t.event_id=d.event_id "
                    "WHERE d.workspace_id=:w AND d.run_id=:r AND t.run_id=:r "
                    "AND t.environment_id='commerce' AND d.event_id=:event"
                ),
                dict(w=str(wid), r=str(run), event=candidate.signal.event_id),
            ).first()
            if row:
                version = Prediction.model_validate_json(row.document).version
                if version:
                    versions.add(version)
                if row.span_id:
                    spans[candidate.service] = row.span_id
        # Require the two latest consecutive complete ticks to be healthy for
        # every implicated service. A later fault invalidates prior recovery.
        if (
            group.recovered
            and end_tick - 5 in data.complete
            and end_tick >= group.recovered
            and end_tick - 5 > group.last
            and data.recent_anomalies.isdisjoint(group.services)
            and 0 < graph.end_us - end_tick * 1000000 < 5000000
        ):
            healthy = db.execute(
                text(
                    "SELECT event_id,service_id AS service,occurred_us,received_at "
                    "FROM telemetry_events WHERE workspace_id=:w AND environment_id='commerce' "
                    "AND run_id=:r AND type='health' AND message='healthy' "
                    "AND occurred_us IN (:first,:last) ORDER BY service_id,occurred_us,event_id"
                ),
                dict(
                    w=str(wid), r=str(run), first=(end_tick - 5) * 1000000, last=end_tick * 1000000
                ),
            )
            healthy_samples = [
                RecoverySample.model_validate(row)
                for row in healthy.mappings()
                if row["service"] in group.services
            ]
            now = time()
            observed = {
                (p.service, p.occurred_us)
                for p in healthy_samples
                if 0 <= now - p.received_at <= FRESH_SECONDS
            }
            if all(
                states.get(s) == "healthy"
                and all((s, t * 1000000) in observed for t in (end_tick - 5, end_tick))
                for s in group.services
            ):
                recovery = "verified"
            elif any(now - p.received_at > FRESH_SECONDS for p in healthy_samples):
                recovery = "stale"
        if not data.latest_receipt or time() - data.latest_receipt > FRESH_SECONDS:
            recovery = "stale"
    return Snapshot.model_validate(
        dict(
            start_us=graph.start_us,
            end_us=graph.end_us,
            latest_receipt=data.latest_receipt,
            group=group,
            model_version=", ".join(sorted(versions)) or None,
            feature_schema=SCHEMA,
            algorithm=VERSION,
            health=states,
            potential_paths=reverse_paths(graph.edges, group.candidates[0].service)
            if group
            else {},
            span_ids=spans,
            topology_revision=sha256(
                "|".join(f"{e.caller}>{e.dependency}" for e in graph.edges).encode()
            ).hexdigest(),
            healthy_samples=healthy_samples,
            recovery=recovery,
        )
    )
