import json
from time import time
from uuid import NAMESPACE_URL, UUID, uuid5

from fastapi import HTTPException
from sqlalchemy import RowMapping, text

from app.identity.access import Access, record
from app.incidents.evidence import inspect, snapshot
from app.incidents.models import (
    TRANSITIONS,
    Create,
    Detail,
    Entry,
    History,
    Incident,
    Level,
    Snapshot,
)
from app.telemetry.models import Environment
from app.telemetry.storage import services

SCOPE = "workspace_id=:w AND environment_id=:env"
ITEM = SCOPE + " AND id=:id"
EVENT = SCOPE + " AND incident_id=:id"
COLUMNS = (
    "id,reference,environment_id,title,description,severity,status,owner,services,tags,"
    "created,detected,acknowledged,resolved,closed,revision,run_id,source_key"
)


def params(wid: UUID, env: Environment, iid: str = "") -> dict[str, object]:
    return dict(w=str(wid), env=env, id=iid, cutoff=int(time()) - 90 * 86400)


def unpack(row: RowMapping) -> Incident:
    return Incident.model_validate(
        {**row, "services": json.loads(row["services"]), "tags": json.loads(row["tags"])}
    )


def get(access: Access, wid: UUID, env: Environment, iid: str) -> Incident:
    row = (
        access.db.execute(
            text("SELECT " + COLUMNS + " FROM incidents WHERE " + ITEM + " AND created>:cutoff"),
            params(wid, env, iid),
        )
        .mappings()
        .first()
    )
    if not row:
        raise HTTPException(404)
    return unpack(row)


def append(
    access: Access,
    wid: UUID,
    i: Incident,
    kind: str,
    payload: dict[str, object],
    *,
    system: bool = False,
) -> None:
    actor = "system" if system else str(access.profile.id) if access.profile else "demo"
    access.db.execute(
        text(
            "INSERT INTO incident_events(workspace_id,environment_id,incident_id,revision,"
            "kind,actor,recorded,request_id,payload) "
            "VALUES(:w,:env,:id,:rev,:kind,:actor,:now,:request,:payload)"
        ),
        {
            **params(wid, i.environment_id, i.id),
            "rev": i.revision,
            "kind": kind,
            "actor": actor,
            "now": int(time()),
            "request": str(access.request.state.request_id),
            "payload": json.dumps(payload, separators=(",", ":")),
        },
    )
    record(
        access.db,
        access.request,
        "incident." + kind,
        None if actor in {"demo", "system"} else actor,
        str(wid),
        i.id,
    )


def insert(
    access: Access,
    wid: UUID,
    env: Environment,
    key: str,
    title: str,
    description: str,
    severity: Level,
    related: list[str],
    run: UUID | None,
    detected: int | None,
) -> Incident:
    iid = str(uuid5(NAMESPACE_URL, f"sentinel/incident/{wid}/{env}/{key}"))
    p = params(wid, env, iid)
    if access.db.scalar(text("SELECT count(*) FROM incidents WHERE workspace_id=:w"), p) >= 512:
        raise HTTPException(429)
    access.db.execute(
        text(
            "INSERT INTO incidents(workspace_id,environment_id,id,reference,source_key,title,"
            "description,severity,status,services,tags,created,revision,run_id,detected) "
            "VALUES(:w,:env,:id,:ref,:key,:title,:description,:severity,'detected',"
            ":services,'[]',:created,1,:run,:detected)"
        ),
        {
            **p,
            "ref": "INC-" + iid[:13].replace("-", "").upper(),
            "key": key,
            "title": title,
            "description": description,
            "severity": severity,
            "services": json.dumps(related),
            "created": int(time()),
            "run": str(run) if run else None,
            "detected": detected,
        },
    )
    return get(access, wid, env, iid)


def create(access: Access, wid: UUID, env: Environment, body: Create) -> Incident:
    if body.service not in services(env):
        raise HTTPException(422)
    key = "manual/" + str(body.request_key)
    p = params(wid, env)
    prior = access.db.scalar(
        text("SELECT id FROM incidents WHERE " + SCOPE + " AND source_key=:key"), {**p, "key": key}
    )
    facts = body.model_dump(mode="json", exclude={"request_key"})
    if prior:
        original = access.db.scalar(
            text("SELECT payload FROM incident_events WHERE " + EVENT + " AND revision=1"),
            params(wid, env, prior),
        )
        if json.loads(original).get("input") != facts:
            raise HTTPException(409)
        return get(access, wid, env, prior)
    incident = insert(
        access,
        wid,
        env,
        key,
        body.title,
        body.description,
        body.severity,
        [body.service],
        None,
        None,
    )
    append(access, wid, incident, "created", {"input": facts})
    return incident


def revise(access: Access, wid: UUID, i: Incident, changes: dict[str, object]) -> Incident:
    columns = {
        "owner",
        "status",
        "severity",
        "services",
        "tags",
        "acknowledged",
        "resolved",
        "closed",
    }
    if changes.keys() - columns:
        raise ValueError("Unknown projection")
    assignments = ["revision=revision+1", *(key + "=:" + key for key in changes)]
    result = access.db.execute(
        text(
            "UPDATE incidents SET "
            + ",".join(assignments)
            + " WHERE "
            + ITEM
            + " AND revision=:old"
        ),
        {**params(wid, i.environment_id, i.id), **changes, "old": i.revision},
    )
    if result.rowcount != 1:
        raise HTTPException(412)
    return get(access, wid, i.environment_id, i.id)


def promote(access: Access, wid: UUID, run: UUID) -> None:
    data = inspect(access.db, wid, run)
    for group in data.groups:
        if group.state == "insufficient":
            continue
        key = f"{run}/{group.key}"
        p = {**params(wid, "commerce"), "key": key}
        existing = access.db.scalar(
            text("SELECT id FROM incidents WHERE " + SCOPE + " AND source_key=:key"), p
        )
        if existing:
            i = get(access, wid, "commerce", existing)
            if i.services != group.services:
                i = revise(access, wid, i, {"services": json.dumps(group.services)})
                append(access, wid, i, "services", {"services": group.services}, system=True)
            if group.recovered and not access.db.scalar(
                text("SELECT 1 FROM incident_events WHERE " + EVENT + " AND kind='recovery'"),
                params(wid, "commerce", i.id),
            ):
                evidence = snapshot(access.db, wid, run, data, group)
                if evidence.recovery == "verified":
                    i = revise(access, wid, i, {})
                    append(
                        access,
                        wid,
                        i,
                        "recovery",
                        {"snapshot": evidence.model_dump(mode="json")},
                        system=True,
                    )
            continue
        leader = group.candidates[0]
        severity: Level = (
            "critical"
            if len(group.services) >= 3 and leader.signal.error_pct >= 10
            else "high"
            if leader.signal.span_error or leader.signal.saturated
            else "medium"
        )
        i = insert(
            access,
            wid,
            "commerce",
            key,
            leader.service + " degradation",
            "Correlated anomalous measurements in the commerce simulator.",
            severity,
            group.services,
            run,
            group.opened,
        )
        evidence = snapshot(access.db, wid, run, data, group)
        prior = next(
            (
                g
                for g in data.groups
                if g.recovered
                and g.recovered < group.opened
                and g.state != "insufficient"
                and g.candidates[0].service == leader.service
            ),
            None,
        )
        facts: dict[str, object] = {"snapshot": evidence.model_dump(mode="json")}
        if prior:
            reference = access.db.scalar(
                text("SELECT reference FROM incidents WHERE " + SCOPE + " AND source_key=:key"),
                {**p, "key": f"{run}/{prior.key}"},
            )
            if reference:
                facts["related_prior_episode"] = reference
        append(access, wid, i, "created", facts, system=True)


def capture(access: Access, wid: UUID, i: Incident) -> Snapshot:
    if not i.run_id:
        raise HTTPException(409)
    run = UUID(i.run_id)
    data = inspect(access.db, wid, run)
    group = next((g for g in data.groups if f"{run}/{g.key}" == i.source_key), None)
    return snapshot(access.db, wid, run, data, group)


def saved(
    access: Access, wid: UUID, i: Incident, rev: int | None = None
) -> tuple[int, Snapshot] | None:
    where = EVENT + " AND kind IN ('created','snapshot','resolution','recovery')"
    if rev is not None:
        where += " AND revision=:rev"
    row = access.db.execute(
        text(
            "SELECT revision,payload FROM incident_events WHERE "
            + where
            + " ORDER BY revision DESC LIMIT 1"
        ),
        {**params(wid, i.environment_id, i.id), "rev": rev},
    ).first()
    if row and (evidence := json.loads(row.payload).get("snapshot")):
        return row.revision, Snapshot.model_validate(evidence)
    return None


def detail(access: Access, wid: UUID, i: Incident) -> Detail:
    evidence = saved(access, wid, i)
    decisions: dict[str, Entry] = {}
    pending: dict[int, Entry] = {}
    rows = access.db.execute(
        text(
            "SELECT revision,kind,actor,recorded,request_id,payload FROM incident_events WHERE "
            + EVENT
            + " AND kind IN ('follow_up','completed','assessment','postmortem') "
            "ORDER BY revision"
        ),
        params(wid, i.environment_id, i.id),
    ).mappings()
    for row in rows:
        facts = json.loads(row["payload"])
        entry = Entry.model_validate({**row, "payload": facts})
        if entry.kind == "follow_up":
            pending[entry.revision] = entry
        elif entry.kind == "completed":
            pending.pop(facts["action_revision"], None)
        else:
            decisions[entry.kind] = entry
    return Detail(
        incident=i,
        transitions=TRANSITIONS[i.status] if access.workspace(wid).role != "viewer" else [],
        latest_snapshot=evidence[1] if evidence else None,
        snapshot_revision=evidence[0] if evidence else None,
        assessment=decisions.get("assessment"),
        postmortem=decisions.get("postmortem"),
        pending_actions=list(pending.values()),
    )


def history(access: Access, wid: UUID, i: Incident, after: int) -> History:
    rows = (
        access.db.execute(
            text(
                "SELECT revision,kind,actor,recorded,request_id,payload FROM incident_events WHERE "
                + EVENT
                + " AND revision>:after ORDER BY revision LIMIT 21"
            ),
            {**params(wid, i.environment_id, i.id), "after": after},
        )
        .mappings()
        .all()
    )
    return History(
        items=[Entry.model_validate({**r, "payload": json.loads(r["payload"])}) for r in rows[:20]],
        next_after=rows[19]["revision"] if len(rows) > 20 else None,
    )
