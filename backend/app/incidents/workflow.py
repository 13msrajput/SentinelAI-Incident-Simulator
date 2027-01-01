import json
from time import time
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import text

from app.identity.access import Access
from app.incidents.evidence import FRESH_SECONDS
from app.incidents.models import (
    TRANSITIONS,
    Action,
    Assessment,
    Assign,
    Capture,
    Classify,
    Command,
    Complete,
    FollowUp,
    Incident,
    ResolutionCheck,
    Review,
    Snapshot,
    Tags,
    Transition,
)
from app.incidents.store import EVENT, append, capture, detail, params, revise, saved


def eligible_owner(access: Access, wid: UUID, value: str | None) -> str | None:
    if value is None:
        return None
    if access.guest:
        if value not in {"self", "demo"}:
            raise HTTPException(422)
        return "demo"
    member = access.private_id() if value == "self" else value
    if not access.db.scalar(
        text(
            "SELECT 1 FROM memberships WHERE workspace_id=:w "
            "AND profile_id=:member AND role!='viewer'"
        ),
        dict(w=str(wid), member=member),
    ):
        raise HTTPException(422)
    return member


def resolution_check(
    access: Access, wid: UUID, i: Incident
) -> tuple[ResolutionCheck, Snapshot | None, int | None]:
    """Use the same checks for operator guidance and the final write transaction."""
    if "resolved" not in TRANSITIONS[i.status]:
        raise HTTPException(409)
    if not i.run_id:
        response = access.db.execute(
            text(
                "SELECT revision,payload FROM incident_events WHERE "
                + EVENT
                + " AND kind IN ('response','reopened') ORDER BY revision DESC LIMIT 1"
            ),
            params(wid, i.environment_id, i.id),
        ).first()
        if response and json.loads(response.payload).get("outcome") == "verified by operator":
            return (
                ResolutionCheck(revision=i.revision, checked_at=time(), state="verified"),
                None,
                response.revision,
            )
        return (
            ResolutionCheck(revision=i.revision, checked_at=time(), state="manual_required"),
            None,
            None,
        )
    run = access.db.execute(
        text("SELECT state,version FROM simulation_runs WHERE workspace_id=:w AND id=:r"),
        dict(w=str(wid), r=i.run_id),
    ).first()
    if not run:
        return (
            ResolutionCheck(revision=i.revision, checked_at=time(), state="unavailable"),
            None,
            None,
        )
    evidence = capture(access, wid, i)
    check = ResolutionCheck(
        revision=i.revision,
        checked_at=time(),
        state=evidence.recovery,
        run_state=run.state,
        run_version=run.version,
        latest_receipt=evidence.latest_receipt,
    )
    if check.state == "verified":
        check.valid_until = min(p.received_at for p in evidence.healthy_samples) + FRESH_SECONDS
    return check, evidence, None


def apply(access: Access, wid: UUID, i: Incident, command: Command) -> Incident:
    if i.revision != command.revision:
        raise HTTPException(412)
    change = command.change
    p = params(wid, i.environment_id, i.id)
    kind: str = change.kind
    updates: dict[str, object] = {}
    payload: dict[str, object] = change.model_dump(mode="json", exclude={"kind"})
    if i.status == "closed" and not isinstance(change, (Review, FollowUp, Complete)):
        raise HTTPException(409)
    if isinstance(change, Transition):
        dst = change.destination
        if dst not in TRANSITIONS[i.status]:
            raise HTTPException(409)
        updates["status"] = dst
        payload["previous"] = i.status
        if dst == "resolved":
            kind = "resolution"
            check, evidence, response_revision = resolution_check(access, wid, i)
            if check.state != "verified":
                raise HTTPException(409, headers={"X-Incident-Reason": check.state})
            if evidence:
                payload["snapshot"] = evidence.model_dump(mode="json")
            else:
                payload["manual_verification_revision"] = response_revision
            updates["resolved"] = int(time())
        if dst == "acknowledged":
            updates["acknowledged"] = int(time())
        if dst == "closed":
            updates["closed"] = int(time())
        if i.status == "resolved" and dst == "investigating":
            updates["resolved"] = None
            kind = "reopened"
    elif isinstance(change, Assign):
        updates["owner"] = eligible_owner(access, wid, change.owner)
        payload.update(previous=i.owner, owner=updates["owner"])
    elif isinstance(change, Classify):
        updates["severity"] = change.severity
        payload["previous"] = i.severity
    elif isinstance(change, Tags):
        updates["tags"] = json.dumps(sorted(set(change.tags)))
        payload["previous"] = i.tags
    elif isinstance(change, Capture):
        if (
            access.db.scalar(
                text(
                    "SELECT count(*) FROM incident_events WHERE " + EVENT + " AND kind='snapshot'"
                ),
                p,
            )
            >= 12
        ):
            raise HTTPException(429)
        payload["snapshot"] = capture(access, wid, i).model_dump(mode="json")
    elif isinstance(change, Assessment):
        past = saved(access, wid, i, change.snapshot)
        if not past:
            raise HTTPException(422)
        group = past[1].group
        if change.decision in {"accepted", "rejected"} and (
            not group or change.service not in {c.service for c in group.candidates}
        ):
            raise HTTPException(422)
        if change.decision == "unknown" and change.service:
            raise HTTPException(422)
        if (
            change.decision == "alternative"
            and change.service
            and change.service not in past[1].health
        ):
            raise HTTPException(422)
        payload["algorithm"] = past[1].algorithm
    elif isinstance(change, Action):
        if change.service not in i.services:
            raise HTTPException(422)
    elif isinstance(change, Review):
        if i.status not in {"resolved", "closed"}:
            raise HTTPException(409)
    elif isinstance(change, FollowUp):
        if i.status not in {"resolved", "closed"}:
            raise HTTPException(409)
        payload["owner"] = eligible_owner(access, wid, change.owner)
    elif isinstance(change, Complete):
        if change.action_revision not in {
            e.revision for e in detail(access, wid, i).pending_actions
        }:
            raise HTTPException(409)
    if i.revision >= 128:
        raise HTTPException(429)
    current = revise(access, wid, i, updates)
    append(access, wid, current, kind, payload)
    return current
