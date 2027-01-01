import json
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import text
from test_identity import System

from app.detection.artifact import DIRECTORY, PIN, Release, active, load_checked
from app.detection.features import FEATURES, STATISTICS, extract, statistic
from app.detection.online import predict
from training.corpus import canonical, groups, prepare, validate_groups

pytest_plugins = ["test_identity"]


def test_split_replay_and_projection(tmp_path, monkeypatch):
    from training import corpus

    cohort = groups()
    validate_groups(cohort)
    for changed in (
        replace(cohort[1], seed=cohort[0].seed),
        replace(cohort[1], start=cohort[0].start + 120),
    ):
        with pytest.raises(ValueError):
            validate_groups([cohort[0], changed])
    subset = [cohort[0], cohort[48], cohort[64]]
    monkeypatch.setattr(corpus, "groups", lambda: subset)
    a, first = prepare(tmp_path / "a")
    b, second = prepare(tmp_path / "b")
    assert a == b and first["checksums"] == second["checksums"]
    for name, digest in first["checksums"].items():
        assert sha256((tmp_path / "a" / name).read_bytes()).hexdigest() == digest
    assert all(not row.history for row in a if row.at == cohort[row.group].start)
    assert all(len(row.history) <= 12 for row in a)
    assert any(row.x is None for row in a)
    for field in ("scenario", "seed", "start_step", "recovery", "affected", "health", "fault"):
        with pytest.raises(ValueError):
            extract({field: 1})
    assert FEATURES == ("latency_ms", "error_pct", "requests_per_second", "cpu_pct", "memory_pct")


def test_baselines_constant_missing_and_no_future():
    m = dict(
        latency_mean=12.0,
        request_count=40.0,
        error_count=1.0,
        cpu_utilization=26.0,
        memory_utilization=40.0,
    )
    x = extract(m)
    assert x == (12, 2.5, 8, 26, 40)
    for override in ({"error_count": 41}, {"request_count": 0}, {"latency_mean": float("nan")}):
        assert extract(m | override) is None
    for method in STATISTICS:
        for prior in ([], [x] * 12):
            assert statistic(method, x, prior, x, (1.0,) * 5) == 0
            assert statistic(method, (100.0, *x[1:]), prior, x, (1.0,) * 5) > 5
    assert predict(None, "gateway", 1, uuid4(), m, []).status == "unavailable"
    assert predict(active(), "gateway", 1, uuid4(), {}, []).status == "missing"


def test_checked_release_refuses_binary_schema_and_cycles(tmp_path: Path):
    digest = json.loads(PIN.read_text())["sha256"]
    release = load_checked(DIRECTORY / (digest + ".json"), digest)
    unsafe = tmp_path / "candidate"
    raw = release.model_dump(mode="json")
    for payload in (
        b"\x80\x04",
        canonical(raw | {"features": list(reversed(FEATURES))}),
        canonical(raw | {"trees": [[[0, 1, 0, 0]]]}),
    ):
        unsafe.write_bytes(payload)
        with pytest.raises(ValueError):
            load_checked(unsafe, digest)
        with pytest.raises(ValueError):
            load_checked(unsafe, sha256(payload).hexdigest())
    assert Release.model_validate(raw) == release


@pytest.mark.anyio
@pytest.mark.parametrize(
    "scenario,service",
    [
        ("database_pool_exhaustion", "database"),
        ("traffic_spike", "gateway"),
        ("memory_pressure", "product"),
    ],
)
async def test_scoped_detection_lifecycle(system: System, scenario, service, monkeypatch):
    c, _, engine = system
    guests = [(await c.post("/api/v1/demo-sessions")).json() for _ in range(2)]
    a, b = guests
    guest = {"Authorization": "Bearer " + a["token"]}
    other = {"Authorization": "Bearer " + b["token"]}
    base = "/api/v1/workspaces/" + a["workspace_id"]
    assert (await c.get(base + "/detection/model")).status_code == 401
    assert (await c.get(base + "/detection/model", headers=other)).status_code == 404
    meta = (await c.get(base + "/detection/model", headers=guest)).json()
    assert meta["available"] and meta["evaluation"]["test_f1"] > 0
    run = (await c.post(base + "/simulation-runs", json={"seed": 42}, headers=guest)).json()
    rid = run["id"]
    url = base + "/simulation-runs/" + rid
    path = base + "/detection/timeline"
    scope = {"run_id": rid, "service_id": service}

    async def history():
        return (await c.get(path, headers=guest, params=scope)).json()

    normal = (await history())["items"][0]
    assert normal["status"] == "scored"
    r = await c.post(
        url,
        headers=guest,
        json={"action": "fault", "version": run["version"], "scenario": scenario},
    )
    assert r.status_code == 200
    signals = await history()
    flagged = signals["items"][0]
    assert flagged["severity"] == "critical" and flagged["score"] >= flagged["threshold"]
    assert len(signals["groups"]) == 1 and service in signals["groups"][0]["services"]
    with engine.connect() as db:
        measurements = dict(
            db.execute(
                text(
                    "SELECT metric,value FROM telemetry_events "
                    "WHERE workspace_id=:w AND run_id=:r AND occurred_us=:us AND service_id=:s "
                    "AND type='metric'"
                ),
                {"w": a["workspace_id"], "r": rid, "us": flagged["at"] * 1000000, "s": service},
            ).all()
        )
    offline = extract(measurements)
    release = active()
    assert offline and release and release.forest_score(offline) == flagged["forest_score"]
    assert [e["value"] for e in flagged["evidence"]] == list(offline)
    detail = base + "/detection/observations/" + flagged["event_id"]
    assert (await c.get(detail, headers=guest)).json() == flagged
    assert (await c.get(detail, headers=other)).status_code == 404
    assert (
        await c.get(path.replace(a["workspace_id"], b["workspace_id"]), headers=other, params=scope)
    ).status_code == 404
    assert (
        await c.post(
            url,
            headers=guest,
            json={"action": "fault", "version": run["version"], "scenario": scenario},
        )
    ).status_code == 412
    assert (await history()) == signals
    opened = signals["groups"][0]["opened"]
    vote = f"{base}/detection/runs/{rid}/groups/{opened}/feedback"
    assert (await c.post(vote, headers=guest, json={"verdict": "useful"})).status_code == 403
    restored = await c.post(
        url, headers=guest, json={"action": "restore", "version": r.json()["version"]}
    )
    assert restored.status_code == 200
    after = await history()
    assert len(after["groups"]) == 1 and after["groups"][0]["recovered"] == after["items"][0]["at"]
    assert after["items"][1] == flagged
    from app.detection import online

    monkeypatch.setattr(online, "active", lambda: None)
    again = await c.post(
        url,
        headers=guest,
        json={"action": "fault", "version": restored.json()["version"], "scenario": scenario},
    )
    assert again.status_code == 200 and (await history())["items"][0]["status"] == "unavailable"
    with engine.begin() as db:
        db.execute(text("DELETE FROM workspaces WHERE id=:w"), {"w": a["workspace_id"]})
        assert db.scalar(text("SELECT count(*) FROM detection_points")) == 0
        assert db.scalar(text("SELECT count(*) FROM detection_groups")) == 0
