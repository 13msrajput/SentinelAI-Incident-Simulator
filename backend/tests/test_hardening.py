"""Synthetic boundary checks for the one-worker native profile."""

import asyncio
import json
import sqlite3
from contextlib import closing
from time import monotonic, perf_counter, time
from uuid import uuid4

import pytest
from sqlalchemy import text
from test_foundation import client_for
from test_identity import System, auth
from test_remediation import command, setup, stage

from app.config import Settings
from app.main import create_app

pytest_plugins = ["test_identity"]
pytestmark = pytest.mark.anyio


async def test_session_contract_and_ambiguous_authority(system: System):
    c, issuer, _ = system
    path = "/api/v1/auth/session"
    for fields in ({"iat": str(int(time()))}, {"aud": ["authenticated", "other"]}):
        assert (await c.get(path, headers=auth(issuer.session(**fields)))).status_code == 401
    headers = list(auth(issuer.session()).items()) + list(auth(issuer.session()).items())
    assert (await c.get(path, headers=headers)).status_code == 400


async def test_unambiguous_input_and_no_echo(system: System, caplog):
    c, issuer, _ = system
    h = {**auth(issuer.session()), "Content-Type": "application/json"}
    path = "/api/v1/workspaces"
    for raw in (
        '{"name":"sentinel-fixture","name":"second"}',
        '{"name":"sentinel-fixture","request_key":NaN}',
        "[" * 40 + "]" * 40,
    ):
        response = await c.post(path, headers=h, content=raw)
        assert response.status_code == 422
        assert "sentinel-fixture" not in response.text + caplog.text
        assert h["Authorization"] not in caplog.text
    assert (await c.get(path, headers=h)).json() == []
    created = await c.post(path, headers=h, json={"name": "Review"})
    url = path + "/" + created.json()["id"] + "/logs?minutes=1&minutes=15"
    assert (await c.get(url, headers=h)).status_code == 422


async def test_preflight_and_window_reset(system: System, monkeypatch):
    c, _, _ = system
    path = "/api/v1/auth/session"
    clock = [monotonic() + 60]
    monkeypatch.setattr("app.identity.limits.monotonic", lambda: clock[0])
    origin = "http://127.0.0.1:5173"
    for site, status in [(origin, 200), ("https://example.invalid", 403)]:
        r = await c.options(path, headers={"Origin": site, "Access-Control-Request-Method": "GET"})
        assert r.status_code == status
        assert r.headers["x-request-id"] and r.headers["cache-control"] == "no-store"
        assert r.headers.get("access-control-allow-origin") == (origin if status == 200 else None)
    for _ in range(120):
        assert (await c.get(path)).status_code == 401
    clock[0] += 57.1
    r = await c.get(path, headers={"Origin": origin})
    assert r.status_code == 429
    assert r.headers["retry-after"] == "3"
    assert "retry-after" in r.headers["access-control-expose-headers"].lower()
    clock[0] += 3
    assert (await c.get(path)).status_code == 401


async def test_stored_citation_binding_and_untrusted_prediction(system: System):
    c, _, engine = system
    h, _, url = await setup(system)
    jobs = url.removesuffix("/remediations") + "/investigations"
    jid = str(uuid4())
    (await c.post(jobs, headers=h, json={"id": jid, "revision": 1})).raise_for_status()
    job = jobs + "/" + jid
    report = (await c.post(job + "/finish", headers=h)).raise_for_status().json()["report"]
    original = (await c.get(url, headers=h)).raise_for_status().json()
    assert original["briefing"] and original["policy"]["can_request"]
    for key, value in (
        ("workspace", str(uuid4())),
        ("incident", str(uuid4())),
        ("environment", "application"),
        ("snapshot", 2),
        ("revision", 2),
        ("sources", {}),
    ):
        with engine.begin() as db:
            db.execute(
                text("UPDATE investigation_reports SET report=:r WHERE id=:j"),
                {"j": jid, "r": json.dumps({**report, key: value})},
            )
        denied = await c.get(job, headers=h)
        assert denied.status_code == 503 and "sources" not in denied.text
        preview = (await c.get(url, headers=h)).raise_for_status().json()
        assert preview["briefing"] is None and preview["digest"] == original["digest"]
    with engine.begin() as db:
        db.execute(
            text("UPDATE investigation_reports SET report=:r WHERE id=:j"),
            {"j": jid, "r": json.dumps(report)},
        )
        db.execute(text("UPDATE prediction_points SET document='{}'"))
        db.execute(text("DELETE FROM telemetry_events WHERE type='log' AND service_id='database'"))
    assert (await c.get(url, headers=h)).json()["recommendation"] is None
    assert (
        await c.post(
            url,
            headers=h,
            json={
                "request_key": str(uuid4()),
                "digest": original["digest"],
                "action": "commerce.restore",
                "prediction": "approve",
            },
        )
    ).status_code == 422
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM remediations")) == 0


async def test_read_snapshot_during_writer_and_expired_verification(system: System):
    c, _, engine = system
    h, sim, url = await setup(system, private=True)
    path, approved = await stage(c, h, url)
    release = command(approved, "release")
    result = (await c.post(path, headers=h, json=release)).raise_for_status().json()
    assert result["state"] == "verifying"
    with engine.begin() as writer:
        writer.exec_driver_sql("BEGIN IMMEDIATE")
        writer.execute(text("UPDATE simulation_runs SET version=99"))
        base = sim.split("/simulation-runs")[0]
        catalog = await c.get(base + "/telemetry/catalog", headers=h)
        assert catalog.status_code == 200 and catalog.json()["run"]["version"] == 3
        writer.rollback()
    with engine.begin() as db:
        db.execute(text("UPDATE identity_sessions SET revoked=1"))
    results = await asyncio.gather(
        *(c.post(path, headers=h, json=body) for body in (release, command(result, "verify")))
    )
    assert [r.status_code for r in results] == [401, 401]
    with engine.connect() as db:
        assert db.scalar(text("SELECT version FROM simulation_runs")) == 3
        assert db.scalar(text("SELECT state FROM remediations")) == "verifying"


async def test_restore_isolated_wal_backup(system: System, tmp_path):
    c, issuer, engine = system
    first, sim, url = await setup(system, private=True)
    second, _, other = await setup(system, private=True)
    path, approved = await stage(c, first, url)
    release = command(approved, "release")
    saved = (await c.post(path, headers=first, json=release)).raise_for_status().json()
    assert saved["state"] == "verifying"
    archive, target = tmp_path / "backup.db", tmp_path / "restored.db"
    assert not archive.exists() and not target.exists()
    with (
        closing(sqlite3.connect(engine.url.database)) as source,
        closing(sqlite3.connect(archive)) as backup,
    ):
        source.execute("PRAGMA query_only=ON")
        source.backup(backup)
        expected = list(source.iterdump())
        start = perf_counter()
        with closing(sqlite3.connect(target)) as restored:
            backup.backup(restored)
            assert restored.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
            assert not restored.execute("PRAGMA foreign_key_check").fetchall()
            assert list(restored.iterdump()) == expected
            assert restored.execute(
                "SELECT count(*) FROM sqlite_master WHERE type='table'"
            ).fetchone() == (21,)
    app = create_app(Settings(target, ()))
    app.state.provider = issuer.provider
    async with client_for(app) as recovered:
        assert (await recovered.get("/api/v1/ready")).status_code == 200
        print("Restore to ready, ms", round((perf_counter() - start) * 1000, 2))
        for own, foreign, headers in ((url, other, first), (other, url, second)):
            assert (await recovered.get(own, headers=headers)).status_code == 200
            assert (await recovered.get(foreign, headers=headers)).status_code == 404
        replay = await recovered.post(path, headers=first, json=release)
        assert replay.raise_for_status().json() == saved
        timeline = url.removesuffix("/remediations") + "/timeline"
        assert (await recovered.get(timeline, headers=first)).json() == (
            await c.get(timeline, headers=first)
        ).json()
        models = sim.split("/simulation-runs")[0] + "/models"
        registry = (await recovered.get(models, headers=first)).raise_for_status().json()
        assert registry["active"] == "outlook-1"
        assert [card["version"] for card in registry["ledger"]["releases"] if card["verified"]] == [
            "outlook-1",
            "outlook-2",
        ]
        with app.state.database.connect() as db:
            assert (
                db.scalar(text("SELECT count(*) FROM remediation_events WHERE state='verifying'"))
                == 1
            )
