"""Deny by default. Decisions are derived afresh on preview, approval and dispatch."""

from time import time
from uuid import UUID

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import text

from app.identity.access import Access
from app.incidents.models import Incident
from app.knowledge.report import Report
from app.remediation.evidence import recommend, verify
from app.remediation.models import Briefing, Policy, Preview, Record
from app.remediation.store import ACTIVE, actor, binding, records
from app.telemetry.simulator import latest

REVIEWERS = {"owner", "administrator", "demo"}
OPERATORS = REVIEWERS | {"engineer"}
CHECKS = [
    "Active commerce incident and unchanged incident revision",
    "Running source with a matching disturbance and unchanged version",
    "Fresh, complete readings corroborated by the incident and topology",
    "Capacity for three intervals and no competing action",
    "An eligible human must approve and release the same proposal",
]


def briefing(a: Access, w: UUID, i: Incident, snapshot: int, target: str) -> Briefing | None:
    """Only expose a resolved, scoped M7 reference. Never read advice as policy."""
    row = a.db.execute(
        text(
            "SELECT id,revision,report FROM investigation_reports WHERE workspace_id=:w AND "
            "environment_id='commerce' AND incident_id=:i AND snapshot=:s AND state='complete' "
            "ORDER BY created DESC,id LIMIT 1"
        ),
        dict(w=str(w), i=i.id, s=snapshot),
    ).first()
    if not row or not row.report:
        return None
    try:
        report = Report.model_validate_json(row.report)
    except ValidationError:
        return None
    if not report.matches(str(w), "commerce", i.id, row.revision, snapshot):
        return None
    for n in (1, 2, 3):
        ref = f"snapshot/{snapshot}/candidates/{n}"
        source = report.sources.get(ref)
        if source and source.fields.get("service") == target:
            return Briefing(
                id=UUID(row.id),
                revision=report.revision,
                snapshot=snapshot,
                citation=ref,
                mode=report.mode,
            )
    return None


def preview(a: Access, w: UUID, i: Incident) -> Preview:
    role = a.workspace(w).role
    history = records(a, w, i)
    current = next((r for r in history if r.state in ACTIVE), None)
    run = latest(a.db, w)
    if not run or str(run.id) != i.run_id:
        run = None
    p = Policy(
        decision="deny",
        reason="Original simulator run unavailable.",
        preconditions=CHECKS,
        approval="Demo operator in this session" if a.guest else "Workspace owner or administrator",
    )
    result = Preview(
        checked=int(time()),
        run_version=run.version if run else None,
        run_state=run.state if run else None,
        policy=p,
        recommendation=None,
        digest=None,
        records=history,
    )
    if history:
        saved = history[0].proposal
        result.briefing = briefing(a, w, i, saved.snapshot, saved.target)
    if current and current.state == "verifying":
        result.verification = verify(a, w, i, run, current)
        p.reason = "Execution complete. Record the verification result before a new review."
        return result
    if current:
        p.can_cancel = role in REVIEWERS or (
            role == "engineer"
            and current.history[1].actor == actor(a)
            and current.state == "awaiting_approval"
        )
        if time() >= current.expires:
            p.reason = "Review expired. Record expiry and request a fresh review."
            return result
    if not run:
        return result
    if i.revision >= 125:
        p.reason = "Insufficient incident revision headroom for verification and resolution."
        return result
    plan, problem = recommend(a, w, i, run)
    if not plan or problem:
        p.reason = problem
        return result
    if current and current.digest != binding(plan):
        p.reason = "Incident, evidence or simulator version changed. Cancel and review again."
        return result
    if not current:
        other = a.db.scalar(
            text(
                "SELECT 1 FROM remediations WHERE workspace_id=:w AND run_id=:r "
                "AND state IN ('awaiting_approval','approved','executing','verifying') "
                "AND expires>:now"
            ),
            dict(w=str(w), r=i.run_id, now=int(time())),
        )
        if other:
            p.reason = "A different incident has a pending action on this run."
            return result
        if (
            len(history) >= 8
            or a.db.scalar(
                text("SELECT count(*) FROM remediations WHERE workspace_id=:w"), dict(w=str(w))
            )
            >= 128
        ):
            p.reason = "Proposal storage limit reached."
            return result
    if not current:
        result.briefing = briefing(a, w, i, plan.snapshot, plan.target)
    result.recommendation = plan
    result.digest = binding(plan)
    if role not in OPERATORS or a.expires_at <= time():
        p.reason = "Read-only access or expired session."
        return result
    if not current:
        p.can_request = True
        p.decision = "review"
        p.reason = "Eligible for human review. Execution is blocked until approval."
        return result
    if role not in REVIEWERS:
        p.reason = "Only an owner or administrator can authorize this action."
        return result
    if current.state == "awaiting_approval":
        p.decision = "review"
        p.reason = "Awaiting your decision. No simulator change has been made."
        p.can_decide = True
    elif current.state == "approved" and current.history[-1].actor == actor(a):
        p.decision = "permit"
        p.reason = "Approval matches. The executor will repeat all checks on release."
        p.can_release = True
    else:
        p.reason = "Only the original eligible approver can release the action."
    return result


def require_access(a: Access, w: UUID, operation: str) -> None:
    role = a.workspace(w).role
    a.request.state.workspace_id = str(w)
    if a.expires_at <= time():
        raise HTTPException(401)
    if operation == "read":
        return
    if operation in {"request", "cancel", "verify"}:
        permitted = OPERATORS
    elif operation in {"approve", "reject", "release"}:
        permitted = REVIEWERS
    else:
        raise HTTPException(403)
    if role not in permitted:
        raise HTTPException(403)


def match(r: Record, view: Preview) -> bool:
    return view.digest == r.digest and view.recommendation == r.proposal
