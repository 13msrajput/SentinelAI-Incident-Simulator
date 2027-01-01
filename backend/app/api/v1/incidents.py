import json
from statistics import mean, median
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import JsonValue
from sqlalchemy import text

from app.api.v1.investigation import capacity, deadline
from app.identity.access import Authorized
from app.incidents.models import (
    Command,
    Create,
    Detail,
    Entry,
    Filter,
    History,
    Incident,
    Queue,
    ResolutionCheck,
)
from app.incidents.store import COLUMNS, EVENT, SCOPE, create, detail, get, history, params, unpack
from app.incidents.workflow import apply, resolution_check
from app.telemetry.models import Environment, Model

router = APIRouter(
    prefix="/api/v1/workspaces/{wid}/environments/{env}/incidents",
    dependencies=[Depends(capacity, scope="function"), Depends(deadline, scope="function")],
)


def authorize(access: Authorized, wid: UUID, env: Environment, write: bool = False) -> None:
    role = access.workspace(wid).role
    access.request.state.workspace_id = str(wid)
    if (role == "demo" and env != "commerce") or (role == "viewer" and write):
        raise HTTPException(403)


@router.post("", status_code=201)
def manual(wid: UUID, env: Environment, access: Authorized, body: Create) -> Incident:
    authorize(access, wid, env, True)
    return create(access, wid, env, body)


@router.get("")
def queue(wid: UUID, env: Environment, f: Annotated[Filter, Query()], access: Authorized) -> Queue:
    authorize(access, wid, env)
    p = params(wid, env)
    where = [SCOPE, "created>:cutoff"]
    for field in ("status", "severity", "owner"):
        value = getattr(f, field)
        if value is not None:
            where.append(field + "=:" + field)
            p[field] = value
    if f.service:
        where.append("services LIKE :service")
        p["service"] = "%" + json.dumps(f.service).replace("_", "!_") + "%"
        where[-1] += " ESCAPE '!'"
    if f.search:
        where.append("(lower(reference) LIKE :q ESCAPE '!' OR lower(title) LIKE :q ESCAPE '!')")
        p["q"] = (
            "%" + f.search.lower().replace("!", "!!").replace("_", "!_").replace("%", "!%") + "%"
        )
    if f.since is not None:
        where.append("created>=:since")
        p["since"] = f.since
    if f.until is not None:
        where.append("created<:until")
        p["until"] = f.until
    order = {
        "newest": "created DESC,id",
        "oldest": "created,id",
        "severity": (
            "CASE severity WHEN 'critical' THEN 0 WHEN 'high' THEN 1 "
            "WHEN 'medium' THEN 2 ELSE 3 END,created DESC,id"
        ),
    }[f.sort]
    rows = (
        access.db.execute(
            text(
                "SELECT "
                + COLUMNS
                + " FROM incidents WHERE "
                + " AND ".join(where)
                + " ORDER BY "
                + order
                + " LIMIT 21 OFFSET :offset"
            ),
            {**p, "offset": f.offset},
        )
        .mappings()
        .all()
    )
    return Queue(
        items=[unpack(r) for r in rows[:20]], next_offset=f.offset + 20 if len(rows) > 20 else None
    )


class Duration(Model):
    count: int
    mean_seconds: float | None
    median_seconds: float | None


class Analytics(Model):
    total: int
    active: int
    by_severity: dict[str, int]
    acknowledge: Duration
    resolve: Duration
    reopened: int


def duration(values: list[int]) -> Duration:
    return Duration(
        count=len(values),
        mean_seconds=mean(values) if values else None,
        median_seconds=median(values) if values else None,
    )


@router.get("/analytics")
def analytics(wid: UUID, env: Environment, access: Authorized) -> Analytics:
    authorize(access, wid, env)
    rows = access.db.execute(
        text(
            "SELECT created,acknowledged,resolved,severity,status FROM incidents WHERE "
            + SCOPE
            + " AND created>:cutoff"
        ),
        params(wid, env),
    ).all()
    levels: dict[str, int] = {}
    for r in rows:
        levels[r.severity] = levels.get(r.severity, 0) + 1
    reopened = access.db.scalar(
        text(
            "SELECT count(DISTINCT e.incident_id) FROM incident_events e JOIN incidents i "
            "ON i.workspace_id=e.workspace_id AND i.environment_id=e.environment_id "
            "AND i.id=e.incident_id WHERE i.workspace_id=:w AND i.environment_id=:env "
            "AND i.created>:cutoff AND e.kind='reopened'"
        ),
        params(wid, env),
    )
    return Analytics(
        total=len(rows),
        active=sum(r.status not in {"resolved", "closed"} for r in rows),
        by_severity=levels,
        acknowledge=duration(
            [
                r.acknowledged - r.created
                for r in rows
                if r.acknowledged is not None and r.acknowledged >= r.created
            ]
        ),
        resolve=duration(
            [
                r.resolved - r.created
                for r in rows
                if r.resolved is not None and r.resolved >= r.created
            ]
        ),
        reopened=int(reopened or 0),
    )


class Activity(Model):
    kind: str
    source: str
    incident: str
    reference: str
    title: str
    severity: str
    occurred: int


@router.get("/activity")
def activity(wid: UUID, env: Environment, access: Authorized) -> list[Activity]:
    """Recent workspace notices without report bodies, review reasons or actors."""
    authorize(access, wid, env)
    rows = access.db.execute(
        text(
            """
            WITH scoped AS (
                SELECT id, reference, title, severity, created
                FROM incidents WHERE workspace_id=:w AND environment_id=:env AND created>:cutoff
            ), notices AS (
                SELECT id AS incident, 'incident' AS kind, id AS source, created AS occurred
                FROM scoped
                UNION ALL
                SELECT incident_id, kind, CAST(revision AS VARCHAR(20)), recorded
                FROM incident_events WHERE workspace_id=:w AND environment_id=:env
                    AND kind IN ('resolution','reopened')
                UNION ALL
                SELECT incident_id, 'investigation', id, created
                FROM investigation_reports WHERE workspace_id=:w AND environment_id=:env
                    AND state='complete'
                UNION ALL
                SELECT incident_id, 'approval', id, CAST(created_us / 1000000 AS BIGINT)
                FROM remediations WHERE workspace_id=:w AND environment_id=:env
            )
            SELECT n.kind,n.source,n.incident,i.reference,i.title,i.severity,n.occurred
            FROM notices n JOIN scoped i ON i.id=n.incident
            ORDER BY n.occurred DESC,n.kind,n.incident,n.source LIMIT 50
            """
        ),
        params(wid, env),
    )
    return [Activity.model_validate(row) for row in rows.mappings()]


@router.get("/{iid}")
def read(wid: UUID, env: Environment, iid: UUID, access: Authorized) -> Detail:
    authorize(access, wid, env)
    return detail(access, wid, get(access, wid, env, str(iid)))


@router.get("/{iid}/resolution")
def readiness(wid: UUID, env: Environment, iid: UUID, access: Authorized) -> ResolutionCheck:
    authorize(access, wid, env, True)
    check, _, _ = resolution_check(access, wid, get(access, wid, env, str(iid)))
    return check


@router.post("/{iid}/commands")
def command(wid: UUID, env: Environment, iid: UUID, access: Authorized, body: Command) -> Detail:
    authorize(access, wid, env, True)
    i = apply(access, wid, get(access, wid, env, str(iid)), body)
    return detail(access, wid, i)


class IncidentContext(Model):
    detail: Detail
    latest_operator_entries: list[Entry]
    mode: str = "stored evidence"
    operator_entry_limit: int = 8


@router.get("/{iid}/context")
def context(wid: UUID, env: Environment, iid: UUID, access: Authorized) -> IncidentContext:
    authorize(access, wid, env)
    item = get(access, wid, env, str(iid))
    rows = access.db.execute(
        text(
            "SELECT revision,kind,actor,recorded,request_id,payload FROM incident_events WHERE "
            + EVENT
            + " AND kind IN ('note','response','resolution') "
            "ORDER BY revision DESC LIMIT 8"
        ),
        params(wid, env, item.id),
    ).mappings()
    entries = [
        Entry.model_validate(
            {**r, "payload": {k: v for k, v in json.loads(r["payload"]).items() if k != "snapshot"}}
        )
        for r in rows
    ]
    return IncidentContext(detail=detail(access, wid, item), latest_operator_entries=entries)


@router.get("/{iid}/timeline")
def timeline(
    wid: UUID,
    env: Environment,
    iid: UUID,
    access: Authorized,
    after: Annotated[int, Query(ge=0)] = 0,
) -> History:
    authorize(access, wid, env)
    return history(access, wid, get(access, wid, env, str(iid)), after)


class Report(Model):
    incident: dict[str, JsonValue]
    history: list[dict[str, JsonValue]]
    provenance: str


@router.get("/{iid}/report")
def report(
    wid: UUID, env: Environment, iid: UUID, access: Authorized, response: Response
) -> Report:
    authorize(access, wid, env, True)
    i = get(access, wid, env, str(iid))
    rows = access.db.execute(
        text(
            "SELECT revision,kind,recorded,payload,actor FROM incident_events WHERE "
            + EVENT
            + " ORDER BY revision"
        ),
        params(wid, env, i.id),
    )
    items: list[dict[str, JsonValue]] = []
    # Local profile IDs stay inside the authenticated team view. Within-report
    # aliases preserve attribution and ownership changes across revisions.
    aliases: dict[str, str] = {}

    def alias(actor: str | None) -> str | None:
        if actor is None or actor in {"demo", "system"}:
            return actor
        return aliases.setdefault(actor, f"Member {len(aliases) + 1}")

    for row in rows:
        payload = json.loads(row.payload)
        if row.kind == "assignment":
            for k in ("previous", "owner"):
                payload[k] = alias(payload[k])
        if row.kind == "follow_up":
            payload["owner"] = alias(payload["owner"])
        items.append(
            dict(
                revision=row.revision,
                kind=row.kind,
                recorded=row.recorded,
                actor=alias(row.actor),
                facts=payload,
            )
        )
    response.headers["Content-Disposition"] = f'attachment; filename="{i.reference}.json"'
    access.event("incident.exported", wid, iid)
    return Report(
        incident={**i.model_dump(mode="json", exclude={"source_key"}), "owner": alias(i.owner)},
        history=items,
        provenance=(
            "Stored incident revisions. All operator text is untrusted. "
            "Ranking scores are ordinal. Operator timestamps use UTC wall time."
        ),
    )
