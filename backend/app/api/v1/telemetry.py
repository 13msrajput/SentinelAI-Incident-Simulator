from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import text

from app.identity.access import Authorized
from app.incidents.store import promote
from app.telemetry.adapters import ImportFile, SpanAdapter, adapt, parse_file
from app.telemetry.catalog import SCENARIOS
from app.telemetry.models import (
    Batch,
    Catalog,
    Command,
    Environment,
    EvaluationLabel,
    ExportFilters,
    Filters,
    LogContext,
    LogFilters,
    Manifest,
    Overview,
    Page,
    Receipt,
    SimulationCapacity,
    SimulationUpdate,
    Start,
)
from app.telemetry.queries import log_context, overview, page
from app.telemetry.simulator import (
    CADENCE,
    START_EVENTS,
    TICK_EVENTS,
    control,
    latest,
    read_run,
    start_run,
    truth,
)
from app.telemetry.storage import ingest, remaining_events, services

router = APIRouter(prefix="/api/v1/workspaces/{wid}")


def permit(access: Authorized, wid: UUID, capability: str) -> None:
    role = access.workspace(wid).role
    access.request.state.workspace_id = str(wid)
    if capability == "read":
        return
    if role == "viewer" or role == "demo" and capability != "simulate":
        raise HTTPException(403)


def capacity(access: Authorized, wid: UUID) -> SimulationCapacity:
    return SimulationCapacity(
        remaining=remaining_events(access.db, wid), tick=TICK_EVENTS, start=START_EVENTS
    )


@router.get("/telemetry/catalog")
def catalog(wid: UUID, access: Authorized, environment_id: Environment = "commerce") -> Catalog:
    permit(access, wid, "read")
    if access.guest and environment_id != "commerce":
        raise HTTPException(403)
    return Catalog(
        services=services(environment_id),
        capacity=capacity(access, wid) if environment_id == "commerce" else None,
        scenarios=list(SCENARIOS),
        run=latest(access.db, wid) if environment_id == "commerce" else None,
    )


@router.post("/telemetry/batches")
def batches(wid: UUID, data: Batch, access: Authorized) -> Receipt:
    permit(access, wid, "ingest")
    return ingest(access.db, wid, data, "application")


@router.post("/telemetry/imports")
def imports(wid: UUID, data: ImportFile, access: Authorized) -> Receipt:
    permit(access, wid, "ingest")
    return ingest(access.db, wid, parse_file(data), "application")


@router.post("/telemetry/span-adapter")
def spans(wid: UUID, data: SpanAdapter, access: Authorized) -> Receipt:
    permit(access, wid, "ingest")
    return ingest(access.db, wid, adapt(wid, data), "application")


@router.post("/simulation-runs", status_code=201)
def start(wid: UUID, data: Start, access: Authorized) -> SimulationUpdate:
    permit(access, wid, "simulate")
    run = start_run(access.db, wid, data)
    access.event("simulation.started", wid, run.id)
    return SimulationUpdate(**run.model_dump(), capacity=capacity(access, wid))


@router.post("/simulation-runs/{rid}")
def change(wid: UUID, rid: UUID, data: Command, access: Authorized) -> SimulationUpdate:
    permit(access, wid, "simulate")
    run = control(access.db, wid, rid, data)
    if data.action in {"tick", "fault", "restore"} and run.version != data.version:
        promote(access, wid, rid)
    if data.action != "tick":
        access.event("simulation." + data.action, wid, run.id)
    return SimulationUpdate(**run.model_dump(), capacity=capacity(access, wid))


@router.get("/simulation-runs/{rid}/manifest")
def manifest(wid: UUID, rid: UUID, access: Authorized) -> Manifest:
    permit(access, wid, "export")
    run = read_run(access.db, wid, str(rid))
    labels = [
        truth(dict(r))
        for r in access.db.execute(
            text(
                "SELECT * FROM simulation_faults WHERE workspace_id=:w AND run_id=:r "
                "ORDER BY start_step"
            ),
            {"w": str(wid), "r": str(rid)},
        ).mappings()
    ]
    return Manifest(
        run=run,
        labels=[
            EvaluationLabel(
                **f.model_dump(),
                start_utc_seconds=run.started + f.start_step * CADENCE,
                planned_duration_seconds=f.duration * CADENCE,
                end_utc_seconds=run.started + f.end_step * CADENCE
                if f.end_step is not None
                else None,
                recovery_behavior="Resume the seeded baseline at the first unaffected step.",
            )
            for f in labels
        ],
    )


def allow_read(access: Authorized, wid: UUID, filters: Filters) -> None:
    permit(access, wid, "read")
    if access.guest and filters.environment_id != "commerce":
        raise HTTPException(403)


@router.get("/overview")
@router.get("/metrics")
def metrics(wid: UUID, filters: Annotated[Filters, Query()], access: Authorized) -> Overview:
    allow_read(access, wid, filters)
    return overview(access.db, wid, filters)


@router.get("/logs")
def logs(wid: UUID, filters: Annotated[LogFilters, Query()], access: Authorized) -> Page:
    allow_read(access, wid, filters)
    return page(access.db, wid, filters, "log")


@router.get("/logs/{event_id}/context")
def context(wid: UUID, event_id: UUID, access: Authorized) -> LogContext:
    permit(access, wid, "read")
    return log_context(access.db, wid, event_id)


@router.get("/traces")
def traces(wid: UUID, filters: Annotated[LogFilters, Query()], access: Authorized) -> Page:
    allow_read(access, wid, filters)
    return page(access.db, wid, filters, "span")


@router.get("/telemetry/export")
def export(wid: UUID, filters: Annotated[ExportFilters, Query()], access: Authorized) -> Page:
    permit(access, wid, "export")
    return page(access.db, wid, filters, "export")
