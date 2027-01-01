import sqlite3
from collections.abc import Iterator
from threading import BoundedSemaphore
from time import monotonic
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.api.v1.telemetry import allow_read
from app.identity.access import Authorized
from app.investigation.correlation import correlate
from app.investigation.graph import reverse_paths
from app.investigation.queries import Investigation, Window, bounds, signals, topology
from app.investigation.traces import Trace, analyze_trace
from app.telemetry.models import Event, Model, Name, TraceId
from app.telemetry.storage import services

slots = BoundedSemaphore(2)


def capacity() -> Iterator[None]:
    if not slots.acquire(blocking=False):
        raise HTTPException(
            429, headers={"Retry-After": "1", "X-Incident-Reason": "query_capacity"}
        )
    try:
        yield
    finally:
        slots.release()


def deadline(access: Authorized) -> Iterator[None]:
    connection = access.db.connection.driver_connection
    if isinstance(connection, sqlite3.Connection):
        limit = monotonic() + 2
        connection.set_progress_handler(lambda: int(monotonic() >= limit), 2000)
        try:
            yield
        except OperationalError as exc:
            if getattr(exc.orig, "sqlite_errorcode", None) == sqlite3.SQLITE_INTERRUPT:
                raise HTTPException(503, headers={"X-Incident-Reason": "query_timeout"}) from None
            raise
        finally:
            connection.set_progress_handler(None, 0)
    else:
        access.db.execute(text("SET LOCAL statement_timeout = '2s'"))
        yield


router = APIRouter(
    prefix="/api/v1/workspaces/{wid}/investigation",
    dependencies=[Depends(capacity, scope="function"), Depends(deadline, scope="function")],
)
Scope = Annotated[Window, Query()]


@router.get("")
def investigate(wid: UUID, f: Scope, access: Authorized) -> Investigation:
    allow_read(access, wid, f)
    scope, args = bounds(access.db, wid, f)
    graph = topology(access.db, f, scope, args)
    groups = []
    if f.run_id:
        frames, complete = signals(access.db, wid, f.run_id, args)
        groups = correlate(frames, graph.edges, complete)
    if f.service_id:
        groups = [g for g in groups if f.service_id in g.services]
    return Investigation(graph=graph, groups=groups[:20], group_count=len(groups))


class Impact(Model):
    origin: str
    paths: dict[str, list[str]]
    states: dict[str, str]


@router.get("/impact/{service}")
def impact(wid: UUID, service: Name, f: Scope, access: Authorized) -> Impact:
    allow_read(access, wid, f)
    scope, args = bounds(access.db, wid, f)
    if service not in services(f.environment_id):
        raise HTTPException(404)
    graph = topology(access.db, f, scope, args)
    paths = reverse_paths(graph.edges, service)
    return Impact(
        origin=service,
        paths=paths,
        states={n.service: n.state for n in graph.nodes if n.service in paths},
    )


class TraceSearch(Window):
    trace_id: TraceId | None = None
    status: Literal["ok", "error", "unset"] | None = None
    min_ms: float = Field(default=0, ge=0, le=300000)
    offset: int = Field(default=0, ge=0, le=12000)


class Summary(Model):
    trace_id: str
    start_us: int
    duration_us: int
    spans: int
    errors: int


class TracePage(Model):
    items: list[Summary]
    next_offset: int | None
    end_us: int


@router.get("/traces")
def search(wid: UUID, f: Annotated[TraceSearch, Query()], access: Authorized) -> TracePage:
    allow_read(access, wid, f)
    scope, args = bounds(access.db, wid, f)
    if f.trace_id:
        scope += " AND trace_id=:trace"
        args["trace"] = f.trace_id
    having = "max(occurred_us+span_us)-min(occurred_us)>=:min_us"
    predicates = []
    if f.service_id:
        predicates.append("service_id=:service")
    if f.status:
        predicates.append("span_status=:status")
    if predicates:
        having += " AND MAX(CASE WHEN " + " AND ".join(predicates) + " THEN 1 ELSE 0 END)=1"
    rows = (
        access.db.execute(
            text(
                "SELECT trace_id,min(occurred_us) AS start_us,"
                "max(occurred_us+span_us)-min(occurred_us) AS duration_us,count(*) AS spans,"
                "sum(CASE WHEN span_status='error' THEN 1 ELSE 0 END) "
                "AS errors FROM telemetry_events WHERE "
                + scope
                + " AND type='span' GROUP BY trace_id HAVING "
                + having
                + " ORDER BY start_us DESC,trace_id LIMIT 21 OFFSET :skip"
            ),
            {
                **args,
                "service": f.service_id,
                "status": f.status,
                "min_us": f.min_ms * 1000,
                "skip": f.offset,
            },
        )
        .mappings()
        .all()
    )
    return TracePage(
        items=[Summary.model_validate(r) for r in rows[:20]],
        next_offset=f.offset + 20 if len(rows) > 20 else None,
        end_us=int(str(args["hi"])),
    )


@router.get("/traces/{trace_id}")
def detail(wid: UUID, trace_id: TraceId, f: Scope, access: Authorized) -> Trace:
    allow_read(access, wid, f)
    scope, args = bounds(access.db, wid, f)
    scope += " AND trace_id=:trace"
    args["trace"] = trace_id

    def events(kind: str, limit: int) -> list[Event]:
        return [
            Event.model_validate_json(doc)
            for doc in access.db.execute(
                text(
                    "SELECT document FROM telemetry_events WHERE "
                    + scope
                    + " AND type=:kind ORDER BY occurred_us,event_id LIMIT :cap"
                ),
                {**args, "kind": kind, "cap": limit},
            ).scalars()
        ]

    spans = events("span", 257)
    if not spans:
        raise HTTPException(404)
    if len(spans) > 256:
        raise HTTPException(422)
    anomalies = list(
        access.db.execute(
            text(
                "SELECT d.event_id FROM detection_points d JOIN (SELECT workspace_id,event_id "
                "FROM telemetry_events WHERE " + scope + " AND type='metric') m "
                "ON d.workspace_id=m.workspace_id AND d.event_id=m.event_id "
                "WHERE d.group_opened IS NOT NULL ORDER BY d.at,d.service_id LIMIT 32"
            ),
            args,
        ).scalars()
    )
    return analyze_trace(trace_id, spans, events("log", 41), anomalies)


@router.get("/evidence/{event_id}")
def evidence(wid: UUID, event_id: UUID, f: Scope, access: Authorized) -> Event:
    allow_read(access, wid, f)
    scope, args = bounds(access.db, wid, f)
    raw = access.db.scalar(
        text(
            "SELECT document FROM telemetry_events WHERE "
            + scope
            + " AND event_id=:id AND type IN ('log','metric','span','health','deployment')"
        ),
        {**args, "id": str(event_id)},
    )
    if not raw:
        raise HTTPException(404)
    return Event.model_validate_json(raw)
