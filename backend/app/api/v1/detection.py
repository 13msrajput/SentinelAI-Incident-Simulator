from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import Field
from sqlalchemy import text

from app.api.v1.telemetry import permit
from app.detection.artifact import Evaluation, installed
from app.detection.features import SCHEMA
from app.detection.online import Alert, Prediction, Timeline
from app.identity.access import Authorized
from app.telemetry.catalog import DEPENDENCIES
from app.telemetry.models import Model, Name
from app.telemetry.simulator import read_run

router = APIRouter(prefix="/api/v1/workspaces/{wid}/detection")


class RunSummary(Model):
    id: UUID
    started: int


class Status(Model):
    available: bool
    schema_id: str = SCHEMA
    version: str | None = None
    algorithm: str | None = None
    threshold: float | None = None
    forest: str | None = None
    evaluation: Evaluation | None = None
    runs: list[RunSummary]


@router.get("/model")
def model(wid: UUID, access: Authorized) -> Status:
    permit(access, wid, "read")
    runs = [
        RunSummary.model_validate(row)
        for row in access.db.execute(
            text(
                "SELECT id,started FROM simulation_runs WHERE workspace_id=:w "
                "ORDER BY created_us DESC,id DESC LIMIT 64"
            ),
            {"w": str(wid)},
        ).mappings()
    ]
    pair = installed()
    if pair is None:
        return Status(available=False, runs=runs)
    release, evaluation = pair
    return Status(
        available=True,
        algorithm=release.algorithm,
        version=release.version,
        threshold=release.threshold,
        forest=release.forest_id,
        evaluation=evaluation,
        runs=runs,
    )


class Scope(Model):
    run_id: UUID
    service_id: Name
    minutes: int = Field(default=15, ge=1, le=1440)
    before: int | None = Field(default=None, ge=0, le=253402300799)


@router.get("/timeline")
def timeline(wid: UUID, scope: Annotated[Scope, Query()], access: Authorized) -> Timeline:
    permit(access, wid, "read")
    run = read_run(access.db, wid, str(scope.run_id))
    if scope.service_id not in DEPENDENCIES:
        raise HTTPException(404)
    args = {
        "w": str(wid),
        "r": str(run.id),
        "s": scope.service_id,
        "min": run.started + 5 * run.step - scope.minutes * 60,
        "before": scope.before if scope.before is not None else 253402300799,
    }
    rows = [
        Prediction.model_validate_json(raw)
        for raw in access.db.execute(
            text(
                "SELECT document FROM detection_points WHERE workspace_id=:w AND run_id=:r "
                "AND service_id=:s AND at>=:min AND at<:before ORDER BY at DESC LIMIT 61"
            ),
            args,
        ).scalars()
    ]
    alerts = []
    for row in access.db.execute(
        text(
            "SELECT opened,last_hit,recovered,feedback FROM "
            "detection_groups WHERE workspace_id=:w AND run_id=:r AND last_hit>=:min "
            "AND opened<:before ORDER BY opened DESC LIMIT 20"
        ),
        args,
    ).mappings():
        counts = access.db.execute(
            text(
                "SELECT service_id,count(*) FROM detection_points "
                "WHERE workspace_id=:w AND run_id=:r AND group_opened=:o GROUP BY service_id "
                "ORDER BY service_id"
            ),
            {**args, "o": row["opened"]},
        ).all()
        alerts.append(Alert(**row, services=[s for s, _ in counts], hits=sum(n for _, n in counts)))
    return Timeline(
        items=rows[:60], groups=alerts, next_before=rows[59].at if len(rows) > 60 else None
    )


@router.get("/observations/{event_id}")
def observation(wid: UUID, event_id: UUID, access: Authorized) -> Prediction:
    permit(access, wid, "read")
    raw = access.db.scalar(
        text("SELECT document FROM detection_points WHERE workspace_id=:w AND event_id=:id"),
        {"w": str(wid), "id": str(event_id)},
    )
    if raw is None:
        raise HTTPException(404)
    return Prediction.model_validate_json(raw)


class Feedback(Model):
    verdict: Literal["useful", "false_alarm"]


@router.post("/runs/{rid}/groups/{opened}/feedback")
def feedback(wid: UUID, rid: UUID, opened: int, data: Feedback, access: Authorized) -> Feedback:
    permit(access, wid, "ingest")
    row = access.db.execute(
        text(
            "UPDATE detection_groups SET feedback=:f WHERE "
            "workspace_id=:w AND run_id=:r AND opened=:o RETURNING opened"
        ),
        {"w": str(wid), "r": str(rid), "o": opened, "f": data.verdict},
    ).first()
    if row is None:
        raise HTTPException(404)
    access.event("detection.feedback", wid, rid)
    return data
