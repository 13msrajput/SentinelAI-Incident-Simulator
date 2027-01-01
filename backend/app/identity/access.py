import logging
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
from time import time
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import Depends, HTTPException, Request
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import OperationalError, TimeoutError

from app.identity.models import Profile, Workspace
from app.identity.provider import Identity, Provider


def digest(value: str) -> str:
    return sha256(value.encode()).hexdigest()


@contextmanager
def transaction(
    engine: Engine, *, snapshot: bool = False, purpose: str = "private", guest_hash: str = ""
) -> Iterator[Connection]:
    try:
        with engine.begin() as db:
            # Serialize the authorization decision, final-owner invariant and mutation.
            if db.dialect.name == "sqlite":
                db.exec_driver_sql("BEGIN" if snapshot else "BEGIN IMMEDIATE")
            else:
                if snapshot:
                    db.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                # Acquire the same transaction lock with the scope setup, before the
                # first authorization read. No tenant table is read in this statement.
                setup = "SELECT " if snapshot else "SELECT pg_advisory_xact_lock(120009), "
                db.execute(
                    text(
                        setup + "set_config('sentinel.purpose', :purpose, true), "
                        "set_config('sentinel.guest', :digest, true)"
                    ),
                    {"purpose": purpose, "digest": guest_hash},
                )
            yield db
    except (OperationalError, TimeoutError) as exc:
        if engine.dialect.name == "postgresql":
            if isinstance(exc, TimeoutError):
                cause = "pool_wait"
            else:
                cause = {"55P03": "lock_wait", "57014": "query_cancelled"}.get(
                    getattr(exc.orig, "sqlstate", ""), "connection"
                )
            logging.getLogger("sentinel.requests").warning(
                '{"event":"storage.unavailable","cause":"%s"}', cause
            )
        raise HTTPException(503) from None


def record(
    db: Connection,
    request: Request,
    action: str,
    actor: str | None = None,
    workspace: str | None = None,
    target: str | None = None,
) -> None:
    db.execute(
        text(
            "INSERT INTO security_events "
            "(id,occurred_at,request_id,workspace_id,actor_id,target_id,action) "
            "VALUES (:id,:at,:rid,:w,:p,:target,:action)"
        ),
        dict(
            id=str(uuid4()),
            at=int(time()),
            rid=str(request.state.request_id),
            w=workspace,
            p=actor,
            target=target,
            action=action,
        ),
    )


def maintain(db: Connection) -> None:
    now = int(time())
    for query in (
        "DELETE FROM incidents WHERE (workspace_id,environment_id,id) IN "
        "(SELECT workspace_id,environment_id,id FROM incidents WHERE created<=:cutoff "
        "ORDER BY created LIMIT 32)",
        "DELETE FROM workspaces WHERE id IN (SELECT id FROM workspaces "
        "WHERE kind='demo' AND expires_at<=:now LIMIT 32)",
        "DELETE FROM security_events WHERE id IN (SELECT id FROM security_events "
        "WHERE occurred_at<:cutoff ORDER BY occurred_at LIMIT 128)",
        "DELETE FROM identity_sessions WHERE id IN (SELECT id FROM identity_sessions "
        "WHERE expires_at<:cutoff LIMIT 128)",
        "DELETE FROM invitations WHERE digest IN (SELECT digest FROM invitations "
        "WHERE expires_at<=:now LIMIT 128)",
    ):
        db.execute(text(query), dict(now=now, cutoff=now - 90 * 86400))


@dataclass
class Access:
    db: Connection
    request: Request
    profile: Profile | None
    identity: Identity | None
    guest: Workspace | None
    expires_at: int

    def private_id(self) -> str:
        if not self.profile:
            raise HTTPException(403)
        return str(self.profile.id)

    def workspaces(self) -> list[Workspace]:
        if self.guest:
            return [self.guest]
        rows = self.db.execute(
            text(
                "SELECT w.id,w.name,m.role FROM workspaces w "
                "JOIN memberships m ON w.id=m.workspace_id "
                "WHERE m.profile_id=:p ORDER BY w.name,w.id"
            ),
            {"p": self.private_id()},
        )
        return [Workspace.model_validate(r) for r in rows.mappings()]

    def workspace(self, wid: UUID) -> Workspace:
        if self.guest:
            if wid == self.guest.id:
                self.scope(wid)
                return self.guest
        else:
            row = (
                self.db.execute(
                    text(
                        "SELECT w.id,w.name,m.role FROM workspaces w "
                        "JOIN memberships m ON w.id=m.workspace_id "
                        "WHERE w.id=:w AND m.profile_id=:p"
                    ),
                    {"w": str(wid), "p": self.private_id()},
                )
                .mappings()
                .first()
            )
            if row:
                self.scope(wid)
                return Workspace.model_validate(row)
        raise HTTPException(404)

    def scope(self, wid: UUID) -> None:
        if self.db.dialect.name == "postgresql":
            self.db.execute(
                text("SELECT set_config('sentinel.workspace', :wid, true)"), {"wid": str(wid)}
            )
        self.request.state.workspace_id = str(wid)

    def event(self, action: str, workspace: UUID | None = None, target: UUID | None = None) -> None:
        record(
            self.db,
            self.request,
            action,
            str(self.profile.id) if self.profile else None,
            str(workspace) if workspace else None,
            str(target) if target else None,
        )


_TELEMETRY_READS = frozenset(
    "/api/v1/workspaces/{wid}/" + suffix
    for suffix in ("telemetry/catalog", "metrics", "overview", "logs", "traces")
)


def establish(request: Request) -> Iterator[Access]:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not 1 <= len(token) <= 8192:
        raise HTTPException(401)
    engine: Engine = request.app.state.database
    # Only these pure reads may share a WAL snapshot with a writer. Other GETs
    # can record exports or expire jobs and still require the write boundary.
    snapshot = request.method == "GET" and request.scope["route"].path in _TELEMETRY_READS
    if request.method == "GET" and engine.dialect.name == "postgresql":
        snapshot = snapshot or request.scope["route"].path in {
            "/api/v1/workspaces/{wid}/investigation",
            "/api/v1/workspaces/{wid}/predictions",
            "/api/v1/workspaces/{wid}/models",
            "/api/v1/workspaces/{wid}/detection/timeline",
        }
    if token.startswith("demo_"):
        with transaction(
            engine, snapshot=snapshot, purpose="guest", guest_hash=digest(token)
        ) as db:
            row = (
                db.execute(
                    text(
                        "SELECT id,name,'demo' AS role,expires_at FROM workspaces "
                        "WHERE kind='demo' AND guest_digest=:digest AND expires_at>:now"
                    ),
                    dict(digest=digest(token), now=int(time())),
                )
                .mappings()
                .first()
            )
            if not row:
                raise HTTPException(401)
            yield Access(db, request, None, None, Workspace.model_validate(row), row["expires_at"])
        return
    provider: Provider = request.app.state.provider
    identity = provider.verify(token)
    params = dict(
        s=identity.session_id, iss=identity.issuer, sub=identity.subject, exp=identity.expires_at
    )
    lookup = text(
        "SELECT p.id,p.display_name,s.revoked,s.expires_at FROM identity_sessions s "
        "JOIN profiles p ON p.id=s.profile_id "
        "WHERE s.id=:s AND p.issuer=:iss AND p.subject=:sub"
    )
    with transaction(engine, snapshot=True) as conn:
        known = conn.scalar(text("SELECT 1 FROM identity_sessions WHERE id=:s"), params)
        if known and snapshot:
            current = conn.execute(lookup, params).mappings().first()
            if not current or current["revoked"] or identity.expires_at <= time():
                raise HTTPException(401)
            if current["expires_at"] >= identity.expires_at:
                profile = Profile.model_validate(current)
                request.state.actor_id = str(profile.id)
                yield Access(conn, request, profile, identity, None, identity.expires_at)
                return
    # Confirm a first session without holding a transaction. Newly issued or
    # extended sessions must recheck the binding under the write lock.
    name = provider.confirmed_name(token, identity) if not known else ""
    with transaction(engine) as db:
        row = db.execute(lookup, params).mappings().first()
        if row and row["revoked"] or identity.expires_at <= time():
            raise HTTPException(401)
        if not row:
            if known or db.scalar(text("SELECT 1 FROM identity_sessions WHERE id=:s"), params):
                raise HTTPException(401)
            db.execute(
                text(
                    "INSERT INTO profiles(id,issuer,subject,display_name) "
                    "VALUES (:p,:iss,:sub,:name) ON CONFLICT (issuer,subject) DO NOTHING"
                ),
                {**params, "p": str(uuid4()), "name": name},
            )
            row = (
                db.execute(
                    text("SELECT id,display_name FROM profiles WHERE issuer=:iss AND subject=:sub"),
                    params,
                )
                .mappings()
                .one()
            )
            db.execute(
                text(
                    "INSERT INTO identity_sessions(id,profile_id,expires_at,revoked) "
                    "VALUES (:s,:p,:exp,false)"
                ),
                {**params, "p": row["id"]},
            )
            record(db, request, "session.opened", row["id"])
        elif row["expires_at"] < identity.expires_at:
            db.execute(
                text(
                    "UPDATE identity_sessions SET expires_at=:exp WHERE id=:s AND expires_at<:exp"
                ),
                params,
            )
        profile = Profile.model_validate(row)
        request.state.actor_id = str(profile.id)
        yield Access(db, request, profile, identity, None, identity.expires_at)


Authorized = Annotated[Access, Depends(establish, scope="function")]
