"""A scoped projection and ordered domain journal in the authorization transaction."""

import json
from time import time, time_ns
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import text

from app.identity.access import Access, digest
from app.incidents.models import Incident
from app.remediation.models import (
    REVIEW_SECONDS,
    Decision,
    Event,
    Facts,
    Policy,
    Proposal,
    Record,
    Request,
    State,
)

ACTIVE = ("awaiting_approval", "approved", "verifying")
TRANSITIONS: dict[str, set[str]] = {
    "proposed": {"awaiting_approval"},
    "awaiting_approval": {"approved", "cancelled", "rejected", "expired"},
    "approved": {"executing", "expired", "cancelled"},
    "executing": {"verifying", "failed"},
    "verifying": {"succeeded", "failed"},
}
ITEM = "workspace_id=:w AND incident_id=:i AND environment_id='commerce'"


def actor(a: Access) -> str:
    return "demo" if a.guest else a.private_id()


def binding(plan: Proposal) -> str:
    return digest(json.dumps(plan.model_dump(mode="json"), sort_keys=True, separators=(",", ":")))


def fingerprint(a: Access, incident: str, pid: UUID | None, cmd: Request | Decision) -> str:
    return digest("|".join([actor(a), incident, str(pid), cmd.model_dump_json()]))


def replay(
    a: Access, w: UUID, i: Incident, pid: UUID | None, cmd: Request | Decision
) -> Record | None:
    row = a.db.execute(
        text(
            "SELECT proposal_id,fingerprint FROM remediation_events "
            "WHERE workspace_id=:w AND request_key=:key"
        ),
        dict(w=str(w), key=str(cmd.request_key)),
    ).first()
    if not row:
        return None
    if row.fingerprint != fingerprint(a, i.id, pid, cmd):
        raise HTTPException(409)
    return load(a, w, i.id, UUID(row.proposal_id))


def load(a: Access, w: UUID, iid: str, pid: UUID) -> Record:
    params = dict(w=str(w), i=iid, p=str(pid))
    row = (
        a.db.execute(
            text(
                "SELECT id,proposal,digest,state,revision,expires "
                "FROM remediations WHERE " + ITEM + " AND id=:p"
            ),
            params,
        )
        .mappings()
        .first()
    )
    if not row:
        raise HTTPException(404)
    events = a.db.execute(
        text(
            "SELECT revision,state,actor,recorded_us,reason,request_id,digest,facts "
            "FROM remediation_events WHERE workspace_id=:w AND proposal_id=:p ORDER BY revision"
        ),
        params,
    ).mappings()
    history = [
        Event.model_validate({**e, "facts": Facts.model_validate_json(e["facts"])}) for e in events
    ]
    rec = Record.model_validate(
        {**row, "proposal": Proposal.model_validate_json(row["proposal"]), "history": history}
    )
    if (
        binding(rec.proposal) != rec.digest
        or rec.proposal.workspace != str(w)
        or rec.proposal.incident != iid
        or not history
        or len(history) != rec.revision
        or history[-1].state != rec.state
        or any(e.digest != rec.digest for e in history)
    ):
        raise HTTPException(409)
    return rec


def records(a: Access, w: UUID, i: Incident) -> list[Record]:
    ids = a.db.scalars(
        text("SELECT id FROM remediations WHERE " + ITEM + " ORDER BY created_us DESC,id LIMIT 8"),
        dict(w=str(w), i=i.id),
    ).all()
    return [load(a, w, i.id, UUID(pid)) for pid in ids]


def append(
    a: Access,
    w: UUID,
    r: Record,
    state: State,
    reason: str,
    facts: Facts,
    cmd: Request | Decision | None = None,
    *,
    system: bool = False,
) -> None:
    initial = r.revision == 0 and state == "proposed"
    if not initial and state not in TRANSITIONS.get(r.state, set()):
        raise HTTPException(409)
    p = dict(
        w=str(w),
        i=r.proposal.incident,
        p=str(r.id),
        old=r.revision,
        state=state,
        current=r.state,
        expires=r.expires,
    )
    updated = a.db.execute(
        text(
            "UPDATE remediations SET state=:state,revision=revision+1,"
            "expires=:expires WHERE " + ITEM + " AND id=:p AND revision=:old AND state=:current"
        ),
        p,
    )
    if updated.rowcount != 1:
        raise HTTPException(412)
    event = Event(
        revision=r.revision + 1,
        state=state,
        actor="system" if system else actor(a),
        recorded_us=time_ns() // 1000,
        reason=reason,
        request_id=str(a.request.state.request_id),
        digest=r.digest,
        facts=facts,
    )
    a.db.execute(
        text(
            "INSERT INTO remediation_events (workspace_id,proposal_id,revision,state,actor,"
            "recorded_us,reason,request_id,request_key,fingerprint,digest,facts) VALUES "
            "(:w,:p,:revision,:state,:actor,:recorded_us,:reason,:request_id,:key,:fp,:digest,:facts)"
        ),
        {
            **p,
            **event.model_dump(),
            "facts": facts.model_dump_json(),
            "key": str(cmd.request_key) if cmd else None,
            "fp": fingerprint(a, r.proposal.incident, None if initial else r.id, cmd)
            if cmd
            else None,
        },
    )
    a.event("remediation." + state, w, r.id)
    r.state = state
    r.revision = event.revision
    r.history.append(event)


def create(a: Access, w: UUID, plan: Proposal, cmd: Request, policy: Policy) -> Record:
    r = Record(
        id=uuid4(),
        proposal=plan,
        digest=binding(plan),
        state="proposed",
        revision=0,
        expires=plan.before.received + REVIEW_SECONDS,
        history=[],
    )
    a.db.execute(
        text(
            "INSERT INTO remediations (workspace_id,id,environment_id,incident_id,run_id,"
            "created_us,"
            "proposal,digest,state,revision,expires) VALUES "
            "(:w,:p,'commerce',:i,:r,:at,:plan,:digest,'proposed',0,:expires)"
        ),
        dict(
            w=str(w),
            p=str(r.id),
            i=plan.incident,
            r=plan.run,
            at=time_ns() // 1000,
            plan=plan.model_dump_json(),
            digest=r.digest,
            expires=r.expires,
        ),
    )
    append(
        a,
        w,
        r,
        "proposed",
        "Deterministic recommendation requested.",
        Facts(decision=policy),
        cmd,
        system=True,
    )
    append(a, w, r, "awaiting_approval", "Submitted for human review.", Facts(decision=policy))
    return r


def expire(a: Access, w: UUID, r: Record, cmd: Decision | None = None) -> bool:
    if r.state not in ACTIVE or time() < r.expires:
        return False
    if r.state == "verifying":
        return False
    append(
        a,
        w,
        r,
        "expired",
        "The review or approval deadline passed.",
        Facts(failure="expired"),
        cmd,
        system=True,
    )
    return True
