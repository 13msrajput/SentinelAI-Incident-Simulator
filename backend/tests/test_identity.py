import asyncio
from collections.abc import AsyncIterator
from time import time
from uuid import uuid4

import jwt
import pytest
from alembic import command
from alembic.config import Config
from httpx import AsyncClient
from issuer_fixture import Issuer
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError
from test_foundation import client_for

from app.config import Settings
from app.identity.access import maintain
from app.main import create_app

type System = tuple[AsyncClient, Issuer, Engine]


@pytest.fixture
async def system(native: tuple[Settings, Config]) -> AsyncIterator[System]:
    settings, config = native
    command.upgrade(config, "0001_native")
    command.upgrade(config, "head")
    issuer = Issuer()
    app = create_app(settings)
    app.state.provider = issuer.provider
    async with client_for(app) as client:
        yield client, issuer, app.state.database
    issuer.client.close()


def auth(session: dict[str, object]) -> dict[str, str]:
    return {"Authorization": "Bearer " + str(session["access_token"])}


@pytest.mark.anyio
async def test_private_claims_and_expiry(system: System) -> None:
    c, issuer, _ = system
    path = "/api/v1/auth/session"
    now = int(time())
    for claims in (
        {"exp": now - 1},
        {"nbf": now + 600},
        {"iat": now + 600},
        {"aud": "other"},
        {"iss": "https://other.invalid"},
        {"role": "service_role"},
        {"is_anonymous": True},
        {"sub": "invalid"},
        {"session_id": "invalid"},
    ):
        assert (await c.get(path, headers=auth(issuer.session(**claims)))).status_code == 401
    assert (await c.get(path, headers=auth(issuer.session(confirmed=False)))).status_code == 403
    other = Issuer()
    assert (await c.get(path, headers=auth(other.session()))).status_code == 401
    other.kid = issuer.kid
    assert (await c.get(path, headers=auth(other.session()))).status_code == 401
    other.client.close()
    assert (
        await c.get(path, headers=auth({"access_token": jwt.encode({"sub": "test"}, "x" * 32)}))
    ).status_code == 401
    assert (await c.get(path)).status_code == 401
    valid = issuer.session()
    accepted = await c.get(path, headers=auth(valid))
    assert accepted.status_code == 200 and accepted.json()["workspaces"] == []
    assert issuer.reads == 1
    issuer.auto_confirm = True
    assert (await c.get(path, headers=auth(issuer.session()))).status_code == 503
    issuer.auto_confirm = False
    assert (await c.post("/api/v1/auth/logout", headers=auth(valid))).status_code == 204
    assert (await c.get(path, headers=auth(valid))).status_code == 401
    issuer.online = False
    assert (await c.get(path, headers=auth(issuer.session()))).status_code == 503


@pytest.mark.anyio
async def test_membership_lifecycle_and_audit(system: System) -> None:
    c, issuer, engine = system
    base = "/api/v1/workspaces"
    owner, peer, third = [auth(issuer.session()) for _ in range(3)]

    async def create(who: dict[str, str]) -> str:
        r = await c.post(base, headers=who, json={"name": "Operations"})
        assert r.status_code == 201
        return base + "/" + r.json()["id"]

    receipt = {"name": "SRE", "request_key": str(uuid4())}
    repeated = [await c.post(base, headers=third, json=receipt) for _ in range(2)]
    assert repeated[0].json()["id"] == repeated[1].json()["id"]
    w = await create(owner)
    foreign = await create(peer)
    assert (await c.get(w, headers=peer)).status_code == 404
    assert (await c.patch(foreign, headers=owner, json={"name": "changed"})).status_code == 404
    assert len((await c.get(base, headers=owner)).json()) == 1
    me = "/api/v1/me"
    assert (
        await c.patch(me, headers=peer, json={"display_name": "Peer", "role": "owner"})
    ).status_code == 422
    peer_id = (await c.patch(me, headers=peer, json={"display_name": "Peer"})).json()["id"]
    owner_id = (await c.get(me, headers=owner)).json()["id"]
    assert (await c.delete(w + "/members/" + owner_id, headers=owner)).status_code == 409
    assert (
        await c.patch(w + "/members/" + peer_id, headers=owner, json={"role": "owner"})
    ).status_code == 404
    invite = await c.post(w + "/members", headers=owner, json={"role": "viewer"})
    code = invite.json()["code"]
    claim = "/api/v1/invitations/accept"
    assert (await c.post(claim, headers=peer, json={"code": code})).status_code == 200
    assert (await c.post(claim, headers=third, json={"code": code})).status_code == 404
    audit = w + "/audit-events"
    assert (await c.get(audit, headers=peer)).status_code == 403
    for role in ["engineer", "administrator", "owner"]:
        assert (
            await c.patch(w + "/members/" + peer_id, headers=peer, json={"role": role})
        ).status_code == 403
    assert (
        await c.patch(w + "/members/" + peer_id, headers=owner, json={"role": "administrator"})
    ).status_code == 204
    assert (
        await c.post(w + "/members", headers=peer, json={"role": "administrator"})
    ).status_code == 403
    assert (
        await c.patch(w + "/members/" + owner_id, headers=peer, json={"role": "viewer"})
    ).status_code == 403
    pending = (await c.post(w + "/members", headers=peer, json={"role": "engineer"})).json()
    assert (await c.delete(w + "/members/" + peer_id, headers=owner)).status_code == 204
    assert (await c.get(w, headers=peer)).status_code == 404
    assert (await c.post(claim, headers=third, json={"code": pending["code"]})).status_code == 404
    events = (await c.get(audit, headers=owner)).json()
    assert invite.headers["x-request-id"] in {e["request_id"] for e in events}
    assert "membership.removed" in {e["action"] for e in events}
    assert code not in repr(events) and owner["Authorization"] not in repr(events)
    with engine.begin() as db, pytest.raises(IntegrityError):
        db.execute(text("UPDATE security_events SET action='changed'"))
    assert (await c.get(foreign + "/audit-events", headers=owner)).status_code == 404


@pytest.mark.anyio
async def test_demo_admission_expiry_and_cleanup(system: System) -> None:
    c, _, engine = system
    base = "/api/v1"
    admissions = [(await c.post(base + "/demo-sessions")).json() for _ in range(2)]
    first, second = admissions
    guest = {"Authorization": "Bearer " + first["token"]}
    own = base + "/workspaces/" + first["workspace_id"]
    assert (await c.get(own, headers=guest)).json()["role"] == "demo"
    assert (
        await c.get(base + "/workspaces/" + second["workspace_id"], headers=guest)
    ).status_code == 404
    assert (await c.get(own + "/audit-events", headers=guest)).status_code == 403
    assert (
        await c.post(base + "/workspaces", headers=guest, json={"name": "Private"})
    ).status_code == 403
    assert (await c.get(base + "/me", headers=guest)).status_code == 403
    with engine.begin() as db:
        assert (
            db.scalar(
                text("SELECT guest_digest FROM workspaces WHERE id=:w"),
                {"w": first["workspace_id"]},
            )
            != first["token"]
        )
        db.execute(
            text("UPDATE workspaces SET expires_at=0 WHERE id=:w"), {"w": first["workspace_id"]}
        )
    assert (await c.get(own, headers=guest)).status_code == 401
    with engine.begin() as db:
        maintain(db)
        assert not db.scalar(
            text("SELECT count(*) FROM workspaces WHERE id=:w"), {"w": first["workspace_id"]}
        )
    for _ in range(3):
        assert (await c.post(base + "/demo-sessions")).status_code == 201
    limited = await c.post(base + "/demo-sessions")
    assert limited.status_code == 429 and limited.headers["retry-after"] == "60"


@pytest.mark.anyio
async def test_invite_race_and_rollback(system: System) -> None:
    c, issuer, engine = system
    owner = auth(issuer.session())
    base = "/api/v1/workspaces"
    r = await c.post(base, headers=owner, json={"name": "Site"})
    wid = r.json()["id"]
    code = (await c.post(f"{base}/{wid}/members", headers=owner, json={"role": "engineer"})).json()[
        "code"
    ]
    peers = [auth(issuer.session()) for _ in range(2)]
    results = await asyncio.gather(
        *(c.post("/api/v1/invitations/accept", headers=h, json={"code": code}) for h in peers)
    )
    assert sorted(r.status_code for r in results) == [200, 404]
    for h, r in zip(peers, results, strict=True):
        if r.status_code == 200:
            assert (await c.get(f"{base}/{wid}/members", headers=h)).status_code == 200
            assert (
                await c.patch(f"{base}/{wid}", headers=h, json={"name": "change"})
            ).status_code == 403
    with engine.begin() as db:
        db.exec_driver_sql(
            "CREATE TRIGGER fail_audit BEFORE INSERT ON security_events "
            "BEGIN SELECT RAISE(ABORT, 'fixture'); END"
        )
    failed = await c.patch(f"{base}/{wid}", headers=owner, json={"name": "Change"})
    assert failed.status_code == 500 and "fixture" not in failed.text
    assert (await c.get(f"{base}/{wid}", headers=owner)).json()["name"] == "Site"


@pytest.mark.anyio
async def test_headers_body_limits_and_origins(system: System) -> None:
    c: AsyncClient = system[0]
    path = "/api/v1/demo-sessions"
    assert (await c.post(path, headers={"origin": "https://other.invalid"})).status_code == 403
    assert (await c.post(path, content="a" * 4097)).status_code == 413
    assert (await c.post(path, content="x")).status_code == 415
    r = await c.get("/api/v1/auth/config")
    assert (
        set(r.json()) == {"issuer", "publishable_key"} and "no-store" in r.headers["cache-control"]
    )
    assert r.headers["referrer-policy"] == "no-referrer"


@pytest.mark.anyio
async def test_rotation_outage_and_account_limit(
    system: System, monkeypatch: pytest.MonkeyPatch
) -> None:
    c, issuer, _ = system
    clock = [1000.0]
    monkeypatch.setattr("app.identity.provider.monotonic", lambda: clock[0])
    first = auth(issuer.session())
    path = "/api/v1/auth/session"
    assert (await c.get(path, headers=first)).status_code == 200
    replacement = Issuer()
    issuer.key, issuer.kid = replacement.key, replacement.kid
    replacement.client.close()
    second = auth(issuer.session())
    assert (await c.get(path, headers=second)).status_code == 401
    clock[0] += 11
    assert (await c.get(path, headers=second)).status_code == 200
    assert (await c.get(path, headers=first)).status_code == 401
    clock[0] += 301
    issuer.online = False
    assert (await c.get(path, headers=second)).status_code == 503
    for _ in range(115):
        assert (await c.get(path)).status_code == 401
    assert (await c.get(path)).status_code == 429


@pytest.mark.anyio
async def test_expired_audit_is_hidden_and_cleaned(system: System) -> None:
    c, issuer, engine = system
    owner = auth(issuer.session())
    path = "/api/v1/workspaces"
    wid = (await c.post(path, headers=owner, json={"name": "Retention"})).json()["id"]
    expired_id = str(uuid4())
    with engine.begin() as db:
        db.execute(
            text(
                "INSERT INTO security_events(id,occurred_at,request_id,workspace_id,action) "
                "VALUES (:id,0,:rid,:wid,'retention.fixture')"
            ),
            {"id": expired_id, "rid": str(uuid4()), "wid": wid},
        )
    listing = await c.get(f"{path}/{wid}/audit-events", headers=owner)
    assert listing.status_code == 200 and expired_id not in listing.text
    with engine.begin() as db:
        maintain(db)
        assert (
            db.scalar(text("SELECT count(*) FROM security_events WHERE id=:id"), {"id": expired_id})
            == 0
        )


def test_reject_private_or_partial_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTH_ISSUER", "https://example.supabase.co/auth/v1")
    monkeypatch.setenv("AUTH_AUDIENCE", "authenticated")
    monkeypatch.setenv("AUTH_PUBLISHABLE_KEY", "sb_secret_private")
    with pytest.raises(ValueError, match="Invalid managed"):
        Settings.load()
