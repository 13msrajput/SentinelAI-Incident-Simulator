from time import time
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field
from sqlalchemy import text

from app.api.v1.investigation import capacity, deadline
from app.api.v1.telemetry import permit
from app.identity.access import Authorized
from app.prediction.online import Point, Shift, Verdict, drift
from app.prediction.registry import (
    Change,
    Registry,
    current,
    decide,
    ledger,
    load,
    registry,
)
from app.telemetry.catalog import DEPENDENCIES
from app.telemetry.models import Model, Name

router = APIRouter(
    prefix="/api/v1/workspaces/{wid}",
    dependencies=[Depends(capacity, scope="function"), Depends(deadline, scope="function")],
)


class Page(Model):
    before: int = Field(default=257, ge=2, le=257)


@router.get("/models")
def models(wid: UUID, access: Authorized, page: Annotated[Page, Query()]) -> Registry:
    permit(access, wid, "read")
    return registry(access, wid, page.before)


@router.post("/models")
def change(wid: UUID, access: Authorized, data: Change) -> Registry:
    return decide(access, wid, data)


class Scope(Model):
    run_id: UUID
    service_id: Name
    before: int = Field(default=253402300799, ge=0, le=253402300799)


class Outlook(Model):
    status: str
    active: str
    items: list[Point]
    next_before: int | None
    shifts: list[Shift]
    age: int | None


@router.get("/predictions")
def predictions(wid: UUID, access: Authorized, scope: Annotated[Scope, Query()]) -> Outlook:
    permit(access, wid, "read")
    db = access.db
    args = dict(w=str(wid), r=str(scope.run_id), s=scope.service_id)
    state = db.scalar(
        text("SELECT state FROM simulation_runs WHERE workspace_id=:w AND id=:r"), args
    )
    if not state or scope.service_id not in DEPENDENCIES:
        raise HTTPException(404)
    version = current(db, wid)
    book = ledger()
    bundle = load(version, book) if book else None
    points = []
    for raw, feedback in db.execute(
        text(
            "SELECT document,feedback FROM prediction_points "
            "WHERE workspace_id=:w AND run_id=:r AND service_id=:s ORDER BY at DESC LIMIT 121"
        ),
        args,
    ):
        p = Point.model_validate_json(raw)
        p.feedback = feedback
        points.append(p)
    latest = points[0] if points else None
    age = max(0, int(time()) - latest.received) if latest else None
    status = latest.status if latest else "insufficient"
    if not bundle:
        status = "unavailable"
    elif latest and (age is None or age > 30 or state != "running" or latest.version != version):
        status = "stale"
    items = [p for p in points if p.at < scope.before]
    return Outlook(
        status=status,
        active=version,
        age=age,
        items=items[:24],
        next_before=items[23].at if len(items) > 24 else None,
        shifts=drift(list(reversed(points)), scope.service_id, bundle, book)
        if bundle and book
        else [],
    )


class Feedback(Model):
    run_id: UUID
    service_id: Name
    at: int = Field(ge=0, le=253402300799)
    verdict: Verdict


@router.post("/predictions/feedback")
def feedback(wid: UUID, access: Authorized, data: Feedback) -> Feedback:
    permit(access, wid, "ingest")
    args = dict(w=str(wid), r=str(data.run_id), s=data.service_id, at=data.at, v=data.verdict)
    where = " WHERE workspace_id=:w AND run_id=:r AND service_id=:s AND at=:at"
    raw = access.db.scalar(text("SELECT document FROM prediction_points" + where), args)
    if not raw or not any(
        r.opened == data.at for r in Point.model_validate_json(raw).risks.values()
    ):
        raise HTTPException(404)
    if (
        access.db.scalar(
            text(
                "UPDATE prediction_points SET feedback=:v"
                + where
                + " AND feedback IS NULL RETURNING at"
            ),
            args,
        )
        is None
    ):
        raise HTTPException(409)
    access.event("prediction.feedback", wid, data.run_id)
    return data
