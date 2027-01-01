import asyncio
import csv
import io
import json
from datetime import UTC, datetime, timedelta
from time import time
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from test_identity import System, auth

from app.config import Settings
from app.db import create_db
from app.telemetry.catalog import DEPENDENCIES, SCENARIOS, affected_services
from app.telemetry.models import Fault, Log, Metric, Notice, Run, Span
from app.telemetry.simulator import generate
from app.telemetry.storage import cleanup

pytest_plugins = ["test_identity"]

BASE = "/api/v1/workspaces"


def log_event(wid: str, message: str = "Request completed") -> dict[str, object]:
    return {
        "workspace_id": wid,
        "environment_id": "application",
        "service_id": "sentinel-api",
        "event_id": str(uuid4()),
        "occurred_at": datetime.now(UTC).isoformat(),
        "payload": {"type": "log", "message": message},
    }


@pytest.mark.anyio
async def test_atomic_batches_and_adapters(system: System) -> None:
    c, issuer, engine = system
    owner = auth(issuer.session())
    wid = (await c.post(BASE, json={"name": "Monitoring"}, headers=owner)).json()["id"]
    path = f"{BASE}/{wid}"
    e = log_event(wid, "Authorization: secret fixture text")
    e["attributes"] = {"password": "fixture", "transport": "test\nfield"}
    e["occurred_at"] = datetime.now(UTC).astimezone().isoformat()

    async def batch(events: list[dict[str, object]]):
        return await c.post(path + "/telemetry/batches", json={"events": events}, headers=owner)

    assert (await batch([e, e])).json() == {"accepted": 1, "duplicates": 1}
    assert (await batch([e])).json() == {"accepted": 0, "duplicates": 1}
    candidate = log_event(wid)
    for override, status in [
        ({"service_id": "database"}, 404),
        ({"workspace_id": str(uuid4())}, 404),
        ({"occurred_at": "2020-01-01T00:00:00"}, 422),
        ({"occurred_at": (datetime.now(UTC) - timedelta(days=8)).isoformat()}, 422),
        ({"payload": {"type": "metric", "name": "cpu_utilization", "unit": "ms", "value": 1}}, 422),
        (
            {"payload": {"type": "metric", "name": "cpu_utilization", "unit": "%", "value": 101}},
            422,
        ),
        ({"payload": {"type": "log", "message": "different"}}, 409),
    ]:
        assert (await batch([candidate, {**e, **override}])).status_code == status
    logs = (await c.get(path + "/logs?environment_id=application", headers=owner)).json()["items"]
    assert len(logs) == 1 and logs[0]["occurred_at"].endswith("Z")
    assert logs[0]["payload"]["message"] == "[redacted]" and logs[0]["attributes"] == {
        "transport": "test field"
    }
    with engine.connect() as db:
        assert "fixture" not in db.scalar(text("SELECT document FROM telemetry_events"))
    assert (await batch([candidate] * 101)).status_code == 422
    assert (
        await c.post(path + "/telemetry/batches", content=b"x" * 262145, headers=owner)
    ).status_code == 413
    file = io.StringIO()
    writer = csv.writer(file)
    writer.writerow(["event_json"])
    writer.writerow([json.dumps(candidate)])
    for format_name, content, count in [
        ("csv", file.getvalue(), 1),
        ("json", json.dumps({"events": [candidate]}), 0),
    ]:
        imported = await c.post(
            path + "/telemetry/imports",
            headers=owner,
            json={"format": format_name, "content": content},
        )
        assert imported.json()["accepted"] == count
    assert (
        await c.post(
            path + "/telemetry/imports", headers=owner, json={"format": "csv", "content": "broken"}
        )
    ).status_code == 422
    start = int(time() * 1e9)
    wire = {
        "traceId": uuid4().hex,
        "spanId": uuid4().hex[:16],
        "name": "server.request",
        "startTimeUnixNano": str(start),
        "endTimeUnixNano": str(start + 3000000),
    }
    for accepted in (1, 0):
        receipt = await c.post(
            path + "/telemetry/span-adapter",
            headers=owner,
            json={"service_name": "sentinel-api", "spans": [wire]},
        )
        assert receipt.json()["accepted"] == accepted
    span = (await c.get(path + "/traces?environment_id=application", headers=owner)).json()[
        "items"
    ][0]
    assert span["payload"]["duration_ms"] == 3 and span["trace_id"] == wire["traceId"]
    assert span["payload"]["status"] == "unset"
    other = uuid4().hex[:16]
    child = {**wire, "spanId": other, "parentSpanId": wire["spanId"]}
    orphan = {**wire, "traceId": uuid4().hex, "parentSpanId": other}
    client_path = path + "/telemetry/span-adapter"
    assert (
        await c.post(
            client_path,
            headers=owner,
            json={"service_name": "sentinel-api", "spans": [child, orphan]},
        )
    ).is_success
    cycle = {**child, "traceId": orphan["traceId"]}
    assert (
        await c.post(
            client_path, headers=owner, json={"service_name": "sentinel-api", "spans": [cycle]}
        )
    ).status_code == 422


@pytest.mark.anyio
async def test_simulation_lifecycle_and_isolation(system: System) -> None:
    c, issuer, engine = system
    owner, peer = auth(issuer.session()), auth(issuer.session())
    wid = (await c.post(BASE, headers=owner, json={"name": "Telemetry"})).json()["id"]
    path = f"{BASE}/{wid}"
    runpath = path + "/simulation-runs"
    guest = (await c.post("/api/v1/demo-sessions")).json()
    visitor = {"Authorization": "Bearer " + guest["token"]}
    own = f"{BASE}/{guest['workspace_id']}"
    assert (await c.get(path + "/overview")).status_code == 401
    for who in [peer, visitor]:
        assert (await c.get(path + "/logs", headers=who)).status_code == 404
        assert (await c.post(runpath, headers=who, json={})).status_code == 404
    assert (await c.get(own + "/telemetry/export", headers=visitor)).status_code == 403
    assert (await c.post(own + "/simulation-runs", headers=visitor, json={})).status_code == 201
    assert len((await c.get(own + "/overview", headers=visitor)).json()["health"]) == 11
    invite = (await c.post(path + "/members", headers=owner, json={"role": "viewer"})).json()
    await c.post("/api/v1/invitations/accept", headers=peer, json={"code": invite["code"]})
    assert (await c.get(path + "/overview", headers=peer)).status_code == 200
    assert (await c.post(runpath, headers=peer, json={})).status_code == 403
    assert (await c.get(path + "/telemetry/export", headers=peer)).status_code == 403
    assert (
        await c.post(path + "/telemetry/batches", headers=peer, json={"events": [log_event(wid)]})
    ).status_code == 403
    pair = await asyncio.gather(
        *(c.post(runpath, headers=owner, json={"seed": 12}) for _ in range(2))
    )
    assert sorted(r.status_code for r in pair) == [201, 409]
    run = next(r.json() for r in pair if r.status_code == 201)
    url = runpath + "/" + run["id"]
    assert (
        await c.post(
            own + "/simulation-runs/" + run["id"],
            headers=visitor,
            json={"action": "stop", "version": 1},
        )
    ).status_code == 404

    async def change(action: str, **extra: object):
        nonlocal run
        r = await c.post(
            url, headers=owner, json={"action": action, "version": run["version"], **extra}
        )
        assert r.status_code == 200, r.text
        run = r.json()

    await change("pause")
    assert (
        await c.post(url, headers=owner, json={"action": "resume", "version": 1})
    ).status_code == 412
    await change("resume")
    await change("fault", scenario="database_pool_exhaustion", duration=2)
    expected = affected_services("database")
    assert run["fault"]["affected"] == expected
    health = (await c.get(path + "/overview", headers=owner)).json()["health"]
    assert sorted(s for s, h in health.items() if h == "degraded") == expected
    logs = (
        await c.get(path + "/logs?service_id=database&severity=error&search=timed", headers=owner)
    ).json()
    event = logs["items"][0]
    detail_path = "/logs/" + event["event_id"] + "/context"
    detail = (await c.get(path + detail_path, headers=owner)).json()
    assert detail["span"]["span_id"] == event["span_id"]
    assert detail["current_count"] == 1 and detail["previous_count"] == 0
    assert (await c.get(own + detail_path, headers=visitor)).status_code == 404
    spans = (await c.get(path + "/traces?trace_id=" + event["trace_id"], headers=owner)).json()[
        "items"
    ]
    assert len(spans) == 11 and event["span_id"] in {s["span_id"] for s in spans}
    for _ in range(2):
        with engine.begin() as db:
            db.execute(text("UPDATE simulation_runs SET last_tick=0 WHERE id=:r"), {"r": run["id"]})
        await change("tick")
    assert run["fault"] is None
    assert set((await c.get(path + "/overview", headers=owner)).json()["health"].values()) == {
        "healthy"
    }
    await change("stop")
    manifest = (await c.get(url + "/manifest", headers=owner)).json()
    assert manifest["labels"][0]["end_step"] == manifest["labels"][0]["start_step"] + 2
    export = path + "/telemetry/export?run_id=" + run["id"] + "&features_only=true"
    p1 = (await c.get(export, headers=owner)).json()
    assert len(p1["items"]) == 100 and all(e["payload"]["type"] == "metric" for e in p1["items"])
    p2 = (
        await c.get(
            export,
            params={"cursor": p1["next_cursor"], "features_only": "true", "run_id": run["id"]},
            headers=owner,
        )
    ).json()
    assert not {e["event_id"] for e in p1["items"]}.intersection(e["event_id"] for e in p2["items"])
    await change("reset")
    assert run["step"] == 0 and run["state"] == "running" and run["seed"] == 12


@pytest.mark.parametrize("scenario", list(SCENARIOS))
def test_seeded_scenarios_and_span_intervals(scenario: str) -> None:
    wid = uuid4()
    origin, symptom, _ = SCENARIOS[scenario]
    f = Fault(
        scenario=scenario,
        origin=origin,
        symptom=symptom,
        affected=affected_services(origin),
        severity="error",
        start_step=1,
        duration=2,
        end_step=None,
    )
    run = Run(
        id=uuid4(),
        started=int(time()),
        seed=42,
        pattern="burst",
        step=1,
        version=2,
        state="running",
        fault=f,
    )
    events = generate(wid, run).events
    assert generate(wid, run).events == events
    origin_events = [e.payload for e in events if e.service_id == origin]
    assert any(isinstance(p, Log) and p.message == symptom for p in origin_events)
    signal = SCENARIOS[scenario][2]
    measurement = next(p for p in origin_events if isinstance(p, Metric) and p.name == signal)
    if measurement.unit == "%":
        assert measurement.value >= 94
    elif signal == "request_count":
        assert measurement.value > 100
    elif signal == "error_count":
        assert measurement.value >= 2
    else:
        assert measurement.value >= 140
    degraded = {
        e.service_id
        for e in events
        if isinstance(e.payload, Notice)
        and e.payload.type == "health"
        and e.payload.message == "degraded"
    }
    assert degraded == set(f.affected)
    spans = {e.span_id: e for e in events if isinstance(e.payload, Span)}
    assert len(spans) == 11 and len({e.trace_id for e in events}) == 1
    assert (
        sum(
            isinstance(e.payload, Span) and e.payload.parent_span_id is None for e in spans.values()
        )
        == 1
    )
    for e in spans.values():
        assert isinstance(e.payload, Span)
        if e.payload.parent_span_id:
            parent = spans[e.payload.parent_span_id]
            assert (
                isinstance(parent.payload, Span) and e.service_id in DEPENDENCIES[parent.service_id]
            )
            assert parent.occurred_at <= e.occurred_at
            assert parent.occurred_at + timedelta(
                milliseconds=parent.payload.duration_ms
            ) >= e.occurred_at + timedelta(milliseconds=e.payload.duration_ms)


@pytest.mark.anyio
async def test_delayed_tick_and_retained_run_history(
    system: System, monkeypatch: pytest.MonkeyPatch
) -> None:
    c, issuer, _ = system
    owner = auth(issuer.session())
    wid = (await c.post(BASE, headers=owner, json={"name": "Timing"})).json()["id"]
    path = f"{BASE}/{wid}"
    clock = int(time())
    monkeypatch.setattr("app.telemetry.simulator.time", lambda: clock)
    run = (await c.post(path + "/simulation-runs", headers=owner, json={})).json()
    command_url = path + "/simulation-runs/" + run["id"]
    params = {"run_id": run["id"], "minutes": 1, "service_id": "gateway"}

    async def view():
        return (await c.get(path + "/overview", headers=owner, params=params)).json()

    assert len((await view())["items"]) == 1
    clock += 100
    monkeypatch.setattr("app.telemetry.queries.time", lambda: clock)
    monkeypatch.setattr("app.telemetry.storage.time", lambda: clock)
    tick = await c.post(command_url, headers=owner, json={"action": "tick", "version": 1})
    assert tick.status_code == 200
    active = await view()
    assert len(active["items"]) == 2
    assert active["latest_received_at"] == clock
    assert active["latest_us"] < (clock - 30) * 1_000_000
    stopped = await c.post(command_url, headers=owner, json={"action": "stop", "version": 2})
    assert stopped.status_code == 200
    assert (await view())["items"] == []
    params["minutes"] = 15
    assert len((await view())["items"]) >= 1
    end = datetime.fromtimestamp(clock, UTC).isoformat()
    clock += 6 * 86400
    history = await c.get(
        path + "/telemetry/export", headers=owner, params={**params, "until": end}
    )
    assert history.status_code == 200 and history.json()["items"]
    clock += 2 * 86400
    expired = await c.get(
        path + "/telemetry/export", headers=owner, params={**params, "until": end}
    )
    assert expired.status_code == 422


@pytest.mark.anyio
async def test_retention_quota_and_rate(system: System, monkeypatch: pytest.MonkeyPatch) -> None:
    c, issuer, engine = system
    owner = auth(issuer.session())
    wid = (await c.post(BASE, headers=owner, json={"name": "Limits"})).json()["id"]
    url = f"{BASE}/{wid}/telemetry/batches"
    monkeypatch.setattr("app.telemetry.storage.WORKSPACE_LIMIT", 1)
    first = {"events": [log_event(wid)]}
    assert (await c.post(url, headers=owner, json=first)).status_code == 200
    assert (await c.post(url, headers=owner, json={"events": [log_event(wid)]})).status_code == 429
    with engine.begin() as db:
        db.execute(text("UPDATE telemetry_events SET occurred_us=0"))
        cleanup(db)
        assert db.scalar(text("SELECT COUNT(*) FROM telemetry_events")) == 0
    for _ in range(28):
        assert (await c.post(url, headers=owner, json=first)).status_code == 200
    assert (await c.post(url, headers=owner, json=first)).status_code == 429


def test_upgrade_preserves_m2(native: tuple[Settings, Config]) -> None:
    settings, config = native
    command.upgrade(config, "0002_identity")
    engine = create_db(settings.database)
    with engine.begin() as db:
        db.execute(
            text("INSERT INTO workspaces(id,name,kind) VALUES ('fixture','Operations','private')")
        )
    command.upgrade(config, "head")
    command.downgrade(config, "0002_identity")
    command.upgrade(config, "head")
    with engine.connect() as db:
        assert db.scalar(text("SELECT name FROM workspaces WHERE id='fixture'")) == "Operations"
        assert not db.execute(text("PRAGMA foreign_key_check")).all()
    engine.dispose()
