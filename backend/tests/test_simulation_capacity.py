"""Exercise the actual workspace ceiling with synthetic, disposable observations."""

import asyncio
from uuid import UUID

import pytest
from sqlalchemy import text
from test_identity import System, auth
from test_telemetry import log_event

from app.telemetry.models import Batch
from app.telemetry.storage import cleanup, ingest

pytest_plugins = ["test_identity"]


@pytest.mark.anyio
async def test_interrupted_tick_and_competing_operators(system: System):
    client, issuer, engine = system
    h = auth(issuer.session())
    wid = (
        await client.post("/api/v1/workspaces", headers=h, json={"name": "Tick reconciliation"})
    ).json()["id"]
    base = "/api/v1/workspaces/" + wid
    run = (
        (
            await client.post(
                base + "/simulation-runs", headers=h, json={"pattern": "burst", "seed": 42}
            )
        )
        .raise_for_status()
        .json()
    )
    path = base + "/simulation-runs/" + run["id"]
    with engine.begin() as db:
        db.execute(text("UPDATE simulation_runs SET last_tick=0 WHERE workspace_id=:w"), {"w": wid})

    async def tick():
        return await client.post(
            path, headers=h, json={"action": "tick", "version": run["version"]}
        )

    with engine.connect() as lock:
        lock.exec_driver_sql("BEGIN IMMEDIATE")
        blocked = await tick()
        assert blocked.status_code == 503
        assert "X-Incident-Reason" not in blocked.headers

    async def current():
        response = await client.get(base + "/telemetry/catalog", headers=h)
        return response.raise_for_status().json()["run"]

    before = await current()
    assert before["step"] == 0 and before["version"] == run["version"]
    results = await asyncio.gather(tick(), tick())
    assert sorted(r.status_code for r in results) == [200, 412]
    after = await current()
    assert after["step"] == 1 and after["version"] == run["version"] + 1
    with engine.connect() as db:
        assert (
            db.scalar(
                text("SELECT count(*) FROM prediction_points WHERE workspace_id=:w"), {"w": wid}
            )
            == 22
        )


@pytest.mark.anyio
async def test_retained_telemetry_exhaustion(system: System, monkeypatch):
    client, issuer, engine = system
    h = auth(issuer.session())
    wid = (await client.post("/api/v1/workspaces", headers=h, json={"name": "Capacity"})).json()[
        "id"
    ]
    base = "/api/v1/workspaces/" + wid
    with engine.begin() as db:
        for start in range(0, 8728, 100):
            batch = Batch.model_validate(
                {"events": [log_event(wid) for _ in range(min(100, 8728 - start))]}
            )
            ingest(db, UUID(wid), batch, "application")
    url = base + "/simulation-runs"
    run = (
        (await client.post(url, headers=h, json={"seed": 42, "pattern": "burst"}))
        .raise_for_status()
        .json()
    )
    path = url + "/" + run["id"]
    for step in range(1, 36):
        with engine.begin() as db:
            db.execute(
                text("UPDATE simulation_runs SET last_tick=0 WHERE workspace_id=:w"), {"w": wid}
            )
        run = (
            (await client.post(path, headers=h, json={"action": "tick", "version": run["version"]}))
            .raise_for_status()
            .json()
        )
        assert run["step"] == step

    def counts():
        with engine.connect() as db:
            return tuple(
                db.scalar(
                    text("SELECT count(*) FROM " + table + " WHERE workspace_id=:w"), {"w": wid}
                )
                for table in ("telemetry_events", "prediction_points", "detection_points")
            )

    assert counts() == (11933, 396, 396)
    forecast = await client.get(
        base + "/predictions", params={"service_id": "gateway", "run_id": run["id"]}, headers=h
    )
    drift, loss = [
        s for s in forecast.raise_for_status().json()["shifts"] if s["name"] == "pressure"
    ]
    assert drift["count"] == 28 and loss["count"] == 26
    assert drift["warning"] and loss["warning"]
    assert round(drift["value"], 3) == 0.361
    assert round(loss["value"], 3) == 0.150 and round(loss["baseline"], 3) == 0.053
    with engine.begin() as db:
        db.execute(text("UPDATE simulation_runs SET last_tick=0 WHERE workspace_id=:w"), {"w": wid})

    async def catalog():
        return (await client.get(base + "/telemetry/catalog", headers=h)).raise_for_status().json()

    for _ in range(2):
        rejected = await client.post(
            path, headers=h, json={"action": "tick", "version": run["version"]}
        )
        assert rejected.status_code == 429
        snapshot = await catalog()
        assert rejected.headers["X-Incident-Reason"] == "telemetry_workspace"
        assert "Retry-After" not in rejected.headers
        assert snapshot["capacity"] == {"remaining": 67, "start": 90, "tick": 89}
        assert run["capacity"] == snapshot["capacity"]
        print(
            "Denied",
            rejected.status_code,
            rejected.headers.get("X-Incident-Reason"),
            "run",
            snapshot["run"]["state"],
            snapshot["run"]["step"],
            "counts",
            counts(),
        )
        assert snapshot["run"]["version"] == run["version"]
        assert counts() == (11933, 396, 396)
    stopped = await client.post(path, headers=h, json={"action": "stop", "version": run["version"]})
    assert stopped.raise_for_status().json()["state"] == "stopped"
    assert (await catalog())["capacity"]["remaining"] == 67
    with engine.begin() as db:
        db.execute(
            text(
                "UPDATE telemetry_events SET occurred_us=0 WHERE workspace_id=:w "
                "AND environment_id='application'"
            ),
            {"w": wid},
        )
        cleanup(db)
    assert (await catalog())["capacity"]["remaining"] == 567
    with monkeypatch.context() as m:
        m.setattr("app.telemetry.storage.GLOBAL_LIMIT", 11433)
        rejected = await client.post(url, headers=h, json={})
        assert rejected.status_code == 429
        assert rejected.headers["X-Incident-Reason"] == "telemetry_storage"
        assert "Retry-After" not in rejected.headers
        assert (await catalog())["run"]["state"] == "stopped"
    assert (await client.post(url, headers=h, json={})).status_code == 201
