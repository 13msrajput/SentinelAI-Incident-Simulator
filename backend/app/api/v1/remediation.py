"""Authorized incident review. Only the internal executor can issue a restore."""

from time import perf_counter, time
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text

from app.api.v1.investigation import capacity, deadline
from app.identity.access import Access, Authorized
from app.incidents import store as incidents
from app.incidents.models import Incident
from app.remediation import store
from app.remediation.evidence import verify
from app.remediation.models import (
    APPROVAL_SECONDS,
    VERIFY_SECONDS,
    Decision,
    Facts,
    Policy,
    Preview,
    Record,
    Request,
)
from app.remediation.policy import match, preview, require_access
from app.telemetry.models import Command
from app.telemetry.simulator import control, latest

router = APIRouter(
    prefix="/api/v1/workspaces/{wid}/environments/commerce/incidents/{iid}/remediations",
    dependencies=[Depends(capacity, scope="function"), Depends(deadline, scope="function")],
)


def incident(a: Access, w: UUID, iid: UUID, op: str) -> Incident:
    require_access(a, w, op)
    return incidents.get(a, w, "commerce", str(iid))


@router.get("")
def dry_run(wid: UUID, iid: UUID, access: Authorized) -> Preview:
    return preview(access, wid, incident(access, wid, iid, "read"))


def timeline(a: Access, w: UUID, r: Record, summary: str) -> None:
    current = incidents.get(a, w, "commerce", r.proposal.incident)
    updated = incidents.revise(a, w, current, {})
    incidents.append(
        a,
        w,
        updated,
        "remediation",
        dict(
            proposal=str(r.id),
            state=r.state,
            target=r.proposal.target,
            action=r.proposal.action,
            summary=summary,
        ),
        system=True,
    )


def finish(a: Access, w: UUID, i: Incident, r: Record, cmd: Decision | None = None) -> None:
    outcome = verify(a, w, i, latest(a.db, w), r)
    if outcome.status == "pending":
        raise HTTPException(409, headers={"X-Incident-Reason": "observing"})
    success = outcome.status == "verified"
    store.append(
        a,
        w,
        r,
        "succeeded" if success else "failed",
        outcome.reason,
        Facts(verification=outcome, failure=None if success else outcome.status),
        cmd,
        system=True,
    )
    timeline(a, w, r, outcome.reason)


@router.post("", status_code=201)
def propose(wid: UUID, iid: UUID, access: Authorized, cmd: Request) -> Record:
    i = incident(access, wid, iid, "request")
    if prior := store.replay(access, wid, i, None, cmd):
        return prior
    # Release expired reservations on other incidents of the same run.
    stale = access.db.execute(
        text(
            "SELECT id,incident_id FROM remediations WHERE workspace_id=:w AND run_id=:r "
            "AND state IN ('approved','awaiting_approval','verifying') AND expires<=:now"
        ),
        dict(w=str(wid), r=i.run_id, now=int(time())),
    ).first()
    if stale:
        r = store.load(access, wid, stale.incident_id, UUID(stale.id))
        if r.state == "verifying":
            finish(access, wid, incidents.get(access, wid, "commerce", stale.incident_id), r)
        else:
            store.expire(access, wid, r)
    view = preview(access, wid, i)
    if not view.policy.can_request or not view.recommendation:
        raise HTTPException(409, headers={"X-Incident-Reason": "policy_denied"})
    if view.digest != cmd.digest:
        raise HTTPException(412)
    return store.create(access, wid, view.recommendation, cmd, view.policy)


def execute(a: Access, w: UUID, r: Record, cmd: Decision, policy: Policy) -> None:
    attempt = uuid4()
    started = perf_counter()
    plan = r.proposal
    store.append(a, w, r, "executing", cmd.reason, Facts(decision=policy, attempt=attempt), cmd)
    try:
        # Domain failures undo the complete effect, including M4/M6/M8 projections.
        # Storage errors propagate and undo the *outer* receipt as well.
        with a.db.begin_nested():
            if time() >= min(r.expires, a.expires_at):
                raise HTTPException(412)
            run = control(
                a.db, w, UUID(plan.run), Command(action="restore", version=plan.run_version)
            )
            if run.fault or run.step != plan.step + 1 or run.version != plan.run_version + 1:
                raise HTTPException(409)
            incidents.promote(a, w, run.id)
            if perf_counter() - started >= 2:
                raise HTTPException(504)
    except HTTPException as exc:
        failure = {429: "capacity", 504: "timeout", 412: "stale"}.get(exc.status_code, "conflict")
        store.append(
            a,
            w,
            r,
            "failed",
            "Simulator transaction rolled back.",
            Facts(attempt=attempt, failure=failure, duration_ms=(perf_counter() - started) * 1000),
            system=True,
        )
        return
    r.expires = int(time()) + VERIFY_SECONDS
    store.append(
        a,
        w,
        r,
        "verifying",
        "Restore committed. Waiting for fresh measurements.",
        Facts(
            attempt=attempt,
            effect_version=run.version,
            duration_ms=(perf_counter() - started) * 1000,
        ),
        system=True,
    )
    timeline(a, w, r, "Human-approved restore committed. Verification pending.")


@router.post("/{pid}")
def decide(wid: UUID, iid: UUID, pid: UUID, access: Authorized, cmd: Decision) -> Record:
    op = cmd.operation
    i = incident(access, wid, iid, op)
    if prior := store.replay(access, wid, i, pid, cmd):
        return prior
    r = store.load(access, wid, i.id, pid)
    if r.revision != cmd.revision or r.digest != cmd.digest:
        raise HTTPException(412)
    if r.state not in store.ACTIVE:
        raise HTTPException(409)
    if store.expire(access, wid, r, cmd):
        return r
    if op == "verify" and r.state == "verifying":
        finish(access, wid, i, r, cmd)
        return r
    view = preview(access, wid, i)
    p = view.policy
    if op == "cancel" and p.can_cancel:
        store.append(access, wid, r, "cancelled", cmd.reason, Facts(decision=p), cmd)
    elif op == "reject" and r.state == "awaiting_approval":
        store.append(access, wid, r, "rejected", cmd.reason, Facts(decision=p), cmd)
    elif not match(r, view):
        raise HTTPException(409, headers={"X-Incident-Reason": "policy_denied"})
    elif op == "approve" and p.can_decide:
        r.expires = min(r.expires, int(time()) + APPROVAL_SECONDS)
        store.append(access, wid, r, "approved", cmd.reason, Facts(decision=p), cmd)
    elif op == "release" and p.can_release:
        execute(access, wid, r, cmd, p)
    else:
        raise HTTPException(409, headers={"X-Incident-Reason": "policy_denied"})
    return r
