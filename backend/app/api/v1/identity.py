from secrets import token_urlsafe
from time import time
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from fastapi import APIRouter, HTTPException, Request, Response
from sqlalchemy import text

from app.identity.access import Authorized, digest, maintain, record, transaction
from app.identity.models import (
    AuditEvent,
    GuestAdmission,
    Invitation,
    InviteClaim,
    InviteEdit,
    Member,
    Profile,
    ProfileEdit,
    PublicConfig,
    RoleEdit,
    SessionInfo,
    Workspace,
    WorkspaceCreate,
    WorkspaceEdit,
)
from app.incidents.store import COLUMNS, append, revise, unpack

router = APIRouter(prefix="/api/v1")


@router.get("/auth/config")
def config(request: Request) -> PublicConfig:
    cfg = request.app.state.provider.config
    return PublicConfig(
        issuer=cfg.issuer if cfg else None, publishable_key=cfg.publishable_key if cfg else None
    )


@router.post("/demo-sessions", status_code=201)
def guest(request: Request) -> GuestAdmission:
    token, wid, expiry = "demo_" + token_urlsafe(32), uuid4(), int(time()) + 1800
    with transaction(request.app.state.database, purpose="admit") as db:
        maintain(db)
        hosted = db.dialect.name == "postgresql"
        if hosted and db.scalar(text("SELECT pg_database_size(current_database())")) >= 350000000:
            raise HTTPException(429)
        count = db.scalar(text("SELECT count(*) FROM workspaces WHERE kind='demo'"))
        if (count or 0) >= (8 if hosted else 32):
            raise HTTPException(429)
        db.execute(
            text(
                "INSERT INTO workspaces(id,name,kind,guest_digest,expires_at) "
                "VALUES (:w,'Demo workspace','demo',:d,:exp)"
            ),
            dict(w=str(wid), d=digest(token), exp=expiry),
        )
        record(db, request, "demo.opened", workspace=str(wid))
    return GuestAdmission(token=token, workspace_id=wid, expires_at=expiry)


@router.get("/auth/session")
def session(access: Authorized) -> SessionInfo:
    return SessionInfo(
        kind="demo" if access.guest else "private",
        expires_at=access.expires_at,
        profile=access.profile,
        workspaces=access.workspaces(),
    )


@router.post("/auth/logout", status_code=204)
def logout(access: Authorized) -> Response:
    if access.guest:
        access.db.execute(text("DELETE FROM workspaces WHERE id=:w"), {"w": str(access.guest.id)})
    elif access.identity:
        access.db.execute(
            text("UPDATE identity_sessions SET revoked=true WHERE id=:s"),
            {"s": access.identity.session_id},
        )
        access.event("session.closed")
    return Response(status_code=204)


@router.get("/me")
def me(access: Authorized) -> Profile:
    if not access.profile:
        raise HTTPException(403)
    return access.profile


@router.patch("/me")
def edit_me(body: ProfileEdit, access: Authorized) -> Profile:
    pid = access.private_id()
    access.db.execute(
        text("UPDATE profiles SET display_name=:n WHERE id=:p"), {"p": pid, "n": body.display_name}
    )
    access.event("profile.updated")
    return Profile(id=UUID(pid), display_name=body.display_name)


@router.get("/workspaces")
def workspaces(access: Authorized) -> list[Workspace]:
    return access.workspaces()


@router.post("/workspaces", status_code=201)
def create_workspace(body: WorkspaceCreate, access: Authorized) -> Workspace:
    pid = access.private_id()
    memberships = access.workspaces()
    wid = (
        uuid5(NAMESPACE_URL, f"urn:sentinel:workspace:{pid}:{body.request_key}")
        if body.request_key
        else uuid4()
    )
    for existing in memberships:
        if existing.id == wid:
            return existing
    if len(memberships) >= 16 or access.db.scalar(
        text("SELECT 1 FROM workspaces WHERE id=:w"), {"w": str(wid)}
    ):
        raise HTTPException(409)
    access.db.execute(
        text("INSERT INTO workspaces(id,name,kind) VALUES (:w,:n,'private')"),
        {"w": str(wid), "n": body.name},
    )
    access.db.execute(
        text("INSERT INTO memberships(workspace_id,profile_id,role) VALUES (:w,:p,'owner')"),
        {"w": str(wid), "p": pid},
    )
    access.event("workspace.created", wid)
    return access.workspace(wid)


@router.get("/workspaces/{wid:uuid}")
def workspace(wid: UUID, access: Authorized) -> Workspace:
    return access.workspace(wid)


@router.patch("/workspaces/{wid:uuid}")
def rename(wid: UUID, body: WorkspaceEdit, access: Authorized) -> Workspace:
    if access.workspace(wid).role not in {"owner", "administrator"}:
        raise HTTPException(403)
    access.db.execute(
        text("UPDATE workspaces SET name=:n WHERE id=:w"), {"w": str(wid), "n": body.name}
    )
    access.event("workspace.renamed", wid)
    return access.workspace(wid)


@router.get("/workspaces/{wid:uuid}/members")
def members(wid: UUID, access: Authorized) -> list[Member]:
    if access.workspace(wid).role == "demo":
        raise HTTPException(403)
    rows = access.db.execute(
        text(
            "SELECT p.id,p.display_name,m.role FROM memberships m "
            "JOIN profiles p ON p.id=m.profile_id WHERE m.workspace_id=:w "
            "ORDER BY p.display_name,p.id"
        ),
        {"w": str(wid)},
    )
    return [Member.model_validate(r) for r in rows.mappings()]


def may_manage(actor_role: str, target_role: str) -> bool:
    return actor_role == "owner" or (
        actor_role == "administrator" and target_role in {"viewer", "engineer"}
    )


@router.post("/workspaces/{wid:uuid}/members", status_code=201)
def invite(wid: UUID, body: InviteEdit, access: Authorized) -> Invitation:
    if not may_manage(access.workspace(wid).role, body.role):
        raise HTTPException(403)
    if (
        access.db.scalar(
            text("SELECT count(*) FROM invitations WHERE workspace_id=:w"), {"w": str(wid)}
        )
        or 0
    ) >= 32:
        raise HTTPException(429)
    token, expiry = token_urlsafe(32), int(time()) + 1800
    access.db.execute(
        text(
            "INSERT INTO invitations(digest,workspace_id,issued_by,role,expires_at) "
            "VALUES (:d,:w,:p,:r,:exp)"
        ),
        dict(d=digest(token), w=str(wid), p=access.private_id(), r=body.role, exp=expiry),
    )
    access.event("invitation.issued." + body.role, wid)
    return Invitation(code=token, expires_at=expiry)


@router.post("/invitations/accept")
def accept(body: InviteClaim, access: Authorized) -> Workspace:
    pid = access.private_id()
    row = (
        access.db.execute(
            text(
                "SELECT i.workspace_id,i.role,m.role AS issuer_role "
                "FROM invitations i JOIN memberships m ON m.workspace_id=i.workspace_id "
                "AND m.profile_id=i.issued_by WHERE i.digest=:d AND i.expires_at>:now"
            ),
            dict(d=digest(body.code), now=int(time())),
        )
        .mappings()
        .first()
    )
    if not row or not may_manage(row["issuer_role"], row["role"]):
        raise HTTPException(404)
    wid = UUID(row["workspace_id"])
    current = access.workspaces()
    if len(current) >= 16 or any(w.id == wid for w in current):
        raise HTTPException(409)
    if (
        access.db.scalar(
            text("SELECT count(*) FROM memberships WHERE workspace_id=:w"), {"w": str(wid)}
        )
        or 0
    ) >= 64:
        raise HTTPException(409)
    access.db.execute(text("DELETE FROM invitations WHERE digest=:d"), {"d": digest(body.code)})
    access.db.execute(
        text("INSERT INTO memberships(workspace_id,profile_id,role) VALUES (:w,:p,:r)"),
        dict(w=str(wid), p=pid, r=row["role"]),
    )
    access.event("membership.joined." + row["role"], wid)
    return access.workspace(wid)


def manage_member(access: Authorized, wid: UUID, member: UUID, role: str | None) -> None:
    actor_role = access.workspace(wid).role
    if actor_role not in {"owner", "administrator"}:
        raise HTTPException(403)
    params = {"w": str(wid), "p": str(member)}
    previous = access.db.scalar(
        text("SELECT role FROM memberships WHERE workspace_id=:w AND profile_id=:p"), params
    )
    if not previous:
        raise HTTPException(404)
    if not may_manage(actor_role, previous) or (role and not may_manage(actor_role, role)):
        raise HTTPException(403)
    if previous == "owner" and role != "owner":
        owners = access.db.scalar(
            text("SELECT count(*) FROM memberships WHERE workspace_id=:w AND role='owner'"), params
        )
        if owners == 1:
            raise HTTPException(409)
    access.db.execute(
        text("DELETE FROM invitations WHERE workspace_id=:w AND issued_by=:p"), params
    )
    if role:
        access.db.execute(
            text("UPDATE memberships SET role=:r WHERE workspace_id=:w AND profile_id=:p"),
            {**params, "r": role},
        )
    else:
        access.db.execute(
            text("DELETE FROM memberships WHERE workspace_id=:w AND profile_id=:p"), params
        )
    if role in {None, "viewer"}:
        assigned = (
            access.db.execute(
                text(
                    "SELECT " + COLUMNS + " FROM incidents WHERE workspace_id=:w AND owner=:p "
                    "AND created>:cutoff"
                ),
                {**params, "cutoff": int(time()) - 90 * 86400},
            )
            .mappings()
            .all()
        )
        for row in assigned:
            current = revise(access, wid, unpack(row), {"owner": None})
            append(
                access,
                wid,
                current,
                "assignment",
                {"previous": str(member), "owner": None, "reason": "Workspace eligibility changed"},
            )
    access.event("membership." + (role or "removed"), wid, member)


@router.patch("/workspaces/{wid:uuid}/members/{member:uuid}", status_code=204)
def change(wid: UUID, member: UUID, body: RoleEdit, access: Authorized) -> Response:
    manage_member(access, wid, member, body.role)
    return Response(status_code=204)


@router.delete("/workspaces/{wid:uuid}/members/{member:uuid}", status_code=204)
def remove(wid: UUID, member: UUID, access: Authorized) -> Response:
    manage_member(access, wid, member, None)
    return Response(status_code=204)


@router.get("/workspaces/{wid:uuid}/audit-events")
def audit(wid: UUID, access: Authorized) -> list[AuditEvent]:
    if access.workspace(wid).role not in {"owner", "administrator"}:
        raise HTTPException(403)
    rows = access.db.execute(
        text(
            "SELECT id,occurred_at,request_id,actor_id,target_id,action "
            "FROM security_events WHERE workspace_id=:w AND occurred_at>=:after "
            "ORDER BY occurred_at DESC,id DESC LIMIT 100"
        ),
        dict(w=str(wid), after=int(time()) - 90 * 86400),
    )
    return [AuditEvent.model_validate(r) for r in rows.mappings()]
