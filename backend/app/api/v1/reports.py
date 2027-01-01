import asyncio
from contextlib import contextmanager, suppress
from time import time
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field, ValidationError
from sqlalchemy import text
from starlette.concurrency import run_in_threadpool

from app.api.v1.incidents import authorize
from app.api.v1.investigation import capacity, deadline
from app.identity.access import Access, Authorized, establish
from app.incidents.store import EVENT, get, params
from app.knowledge.report import Report, assemble
from app.telemetry.models import Environment, Model

PREFIX = "/api/v1/workspaces/{wid}/environments/{env}/incidents/{iid}/investigations"
router = APIRouter(prefix=PREFIX)
protected = [Depends(capacity, scope="function"), Depends(deadline, scope="function")]
active: dict[tuple[UUID, UUID, UUID], asyncio.Event] = {}
State = Literal["prepared", "generating", "complete", "cancelled", "expired"]
Mode = Literal["deterministic", "local_llm"]


class Start(Model):
    id: UUID
    revision: int = Field(ge=1)
    snapshot: int | None = Field(default=None, ge=1)
    mode: Mode = "deterministic"


class Job(Model):
    id: UUID
    revision: int
    snapshot: int | None
    requested: Mode
    state: State
    created: int


class Result(Job):
    report: Report | None = None


COLUMNS = "id,revision,snapshot,requested,state,created"
TARGET = EVENT + " AND id=:job"


def scoped(
    access: Access, wid: UUID, env: Environment, iid: UUID, write: bool = False
) -> dict[str, object]:
    authorize(access, wid, env, write)
    get(access, wid, env, str(iid))
    p = params(wid, env, str(iid))
    access.db.execute(
        text(
            "UPDATE investigation_reports SET state='expired',report=NULL WHERE "
            "workspace_id=:w AND state IN ('prepared','generating') AND created<=:expiry"
        ),
        {**p, "expiry": int(time()) - 90},
    )
    return p


def load(access: Access, p: dict[str, object], include: bool = False) -> Result:
    row = (
        access.db.execute(
            text(
                "SELECT "
                + COLUMNS
                + (",report" if include else "")
                + " FROM investigation_reports WHERE "
                + TARGET
            ),
            p,
        )
        .mappings()
        .first()
    )
    if not row:
        raise HTTPException(404)
    report = None
    if include and row["state"] in {"prepared", "generating", "complete"}:
        try:
            report = Report.model_validate_json(row["report"])
        except ValidationError:
            raise HTTPException(503) from None
        if not report.matches(p["w"], p["env"], p["id"], row["revision"], row["snapshot"]):
            raise HTTPException(503)
    return Result(**dict(row, report=report))


@router.get("", dependencies=protected)
def history(wid: UUID, env: Environment, iid: UUID, access: Authorized) -> list[Job]:
    p = scoped(access, wid, env, iid)
    return [
        Job.model_validate(row)
        for row in access.db.execute(
            text(
                "SELECT "
                + COLUMNS
                + " FROM investigation_reports WHERE "
                + EVENT
                + " ORDER BY created DESC,id LIMIT 24"
            ),
            p,
        ).mappings()
    ]


@router.get("/{jid}", dependencies=protected)
def read(wid: UUID, env: Environment, iid: UUID, jid: UUID, access: Authorized) -> Result:
    p = scoped(access, wid, env, iid)
    result = load(access, {**p, "job": str(jid)}, True)
    if result.state != "complete":
        result.report = None
    return result


@router.post("", dependencies=protected)
def prepare(wid: UUID, env: Environment, iid: UUID, access: Authorized, body: Start) -> Job:
    p = {**scoped(access, wid, env, iid, True), "job": str(body.id)}
    i = get(access, wid, env, str(iid))
    if body.mode == "local_llm" and (access.guest or access.db.dialect.name == "postgresql"):
        raise HTTPException(403)
    if access.db.scalar(text("SELECT 1 FROM investigation_reports WHERE " + TARGET), p):
        job = load(access, p)
        if (
            (job.requested, job.revision) != (body.mode, body.revision)
            or body.snapshot is not None
            and job.snapshot != body.snapshot
        ):
            raise HTTPException(409)
        return job
    if i.revision != body.revision:
        raise HTTPException(412)
    if access.db.scalar(
        text(
            "SELECT 1 FROM investigation_reports WHERE workspace_id=:w AND state IN "
            "('prepared','generating')"
        ),
        p,
    ):
        raise HTTPException(409)
    if (
        access.db.scalar(text("SELECT count(*) FROM investigation_reports WHERE " + EVENT), p) >= 24
        or access.db.scalar(
            text("SELECT count(*) FROM investigation_reports WHERE workspace_id=:w"), p
        )
        >= 128
    ):
        raise HTTPException(429, headers={"X-Incident-Reason": "investigation_storage"})
    if (
        access.db.scalar(
            text(
                "SELECT count(*) FROM investigation_reports WHERE workspace_id=:w "
                "AND created>:minute"
            ),
            {**p, "minute": int(time()) - 60},
        )
        >= 6
    ):
        raise HTTPException(
            429, headers={"Retry-After": "60", "X-Incident-Reason": "investigation_rate"}
        )
    report = assemble(access, wid, i, body.snapshot)
    access.db.execute(
        text(
            "INSERT INTO investigation_reports(workspace_id,environment_id,"
            "incident_id,id,created,revision,snapshot,requested,state,report) "
            "VALUES(:w,:env,:id,:job,:at,:rev,:snap,:mode,'prepared',:report)"
        ),
        {
            **p,
            "at": int(time()),
            "rev": i.revision,
            "snap": report.snapshot,
            "mode": body.mode,
            "report": report.model_dump_json(),
        },
    )
    access.event("investigation.prepared", wid, body.id)
    return load(access, p)


@router.post("/{jid}/cancel", dependencies=protected)
async def cancel(wid: UUID, env: Environment, iid: UUID, jid: UUID, access: Authorized) -> Job:
    p = {**scoped(access, wid, env, iid, True), "job": str(jid)}
    job = load(access, p)
    if job.state in {"prepared", "generating"}:
        access.db.execute(
            text("UPDATE investigation_reports SET state='cancelled',report=NULL WHERE " + TARGET),
            p,
        )
        access.event("investigation.cancelled", wid, jid)
        if event := active.get((wid, iid, jid)):
            event.set()
    return load(access, p)


def phase(
    request: Request,
    wid: UUID,
    env: Environment,
    iid: UUID,
    jid: UUID,
    completed: Report | None = None,
) -> Result:
    # Release SQLite's write lock before model I/O. Recheck the live principal on finalization.
    with contextmanager(establish)(request) as access, contextmanager(deadline)(access):
        p = {**scoped(access, wid, env, iid, True), "job": str(jid)}
        job = load(access, p, True)
        if completed is None and job.state == "prepared":
            access.db.execute(
                text("UPDATE investigation_reports SET state='generating' WHERE " + TARGET), p
            )
        elif completed is not None and job.state == "generating":
            access.db.execute(
                text(
                    "UPDATE investigation_reports SET state='complete',report=:report WHERE "
                    + TARGET
                ),
                {
                    **p,
                    "report": Report.model_validate_json(
                        completed.model_dump_json()
                    ).model_dump_json(),
                },
            )
            access.event("investigation.completed", wid, jid)
            return load(access, p, True)
        return job


@router.post("/{jid}/finish")
async def finish(wid: UUID, env: Environment, iid: UUID, jid: UUID, request: Request) -> Result:
    key = (wid, iid, jid)
    job = await run_in_threadpool(phase, request, wid, env, iid, jid)
    if job.state == "generating":
        raise HTTPException(409)
    if job.state != "prepared" or job.report is None:
        return job
    event = asyncio.Event()
    active[key] = event
    try:
        if job.requested == "local_llm":
            if not request.app.state.local_inference:
                job.report.provider_status = "Local inference disabled"
            elif len(active) > 1:
                job.report.provider_status = "Local inference busy"
            else:
                import httpx

                from app.knowledge.provider import explain

                async with httpx.AsyncClient(
                    timeout=40, trust_env=False, follow_redirects=False
                ) as client:
                    task = asyncio.create_task(explain(job.report, client))
                    stop = asyncio.create_task(event.wait())
                    try:
                        await asyncio.wait(
                            {task, stop},
                            return_when=asyncio.FIRST_COMPLETED,
                            timeout=max(0, job.created + 90 - time()),
                        )
                    finally:
                        for pending in (task, stop):
                            if not pending.done():
                                pending.cancel()
                            with suppress(asyncio.CancelledError):
                                await pending
        return await run_in_threadpool(phase, request, wid, env, iid, jid, job.report)
    finally:
        active.pop(key, None)
