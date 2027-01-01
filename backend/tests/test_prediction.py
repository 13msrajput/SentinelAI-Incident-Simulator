import json
from dataclasses import replace
from hashlib import sha256
from time import time
from uuid import uuid4

import pytest
from alembic import command
from sqlalchemy import inspect, text
from test_identity import System, auth

from app.db import create_db
from app.prediction import registry
from app.prediction.core import (
    NAMES,
    Bundle,
    Risk,
    forecast,
    future,
    project,
    should_open,
    warning,
)
from app.prediction.online import Point, drift, predict, shift
from app.prediction.registry import CANDIDATE, DEFAULT, checked, ledger, load
from training.corpus import canonical
from training.predictive_data import build, groups, validate

pytest_plugins = ["test_identity"]

NORMAL = (20.0, 0.0, 9.0, 30.0, 40.0)
SLOW = (101.0, 0.0, 9.0, 30.0, 40.0)


def test_partition_integrity_and_replay(tmp_path):
    items = groups()
    validate(items)
    assert [sum(g.split == k for g in items) for k in ("train", "validation", "test")] == [
        48,
        16,
        16,
    ]
    for change in (dict(seed=items[0].seed), dict(start=items[0].start + 250), dict(split="test")):
        with pytest.raises(ValueError):
            validate([items[0], replace(items[1], **change), items[2]])
    with pytest.raises(ValueError):
        build([items[0], items[-1]], tmp_path)
    one, a = build(items[:1], tmp_path)
    two, b = build(items[:1], tmp_path)
    assert one == two and a == b
    assert sha256((tmp_path / "train.jsonl").read_bytes()).hexdigest() == a["sha256"]
    assert one[0].at == items[0].start + 25
    assert replace(one[0], following=(SLOW, SLOW), category="unseen").x == one[0].x
    assert not any(
        k in name
        for k in (
            "fault",
            "origin",
            "pattern",
            "scheduled",
            "at_",
            "incident",
            "seed",
            "step",
            "category",
            "future",
        )
        for name in NAMES
    )


def test_test_generation_requires_a_persisted_selection(monkeypatch, tmp_path):
    from training import outlook

    class StopAtTest(Exception):
        pass

    def guarded_build(items, folder):
        if items[0].split == "test":
            lock = json.loads((folder / "selection.json").read_bytes())
            assert "test" not in lock and lock["selected"] and lock["methods"]
            raise StopAtTest
        return build(items[:2], folder)

    monkeypatch.setattr(outlook, "OUT", tmp_path)
    monkeypatch.setattr(outlook, "build", guarded_build)
    with pytest.raises(StopAtTest), outlook.threadpool_limits(limits=1):
        outlook.run()


def test_release_selection_matches_frozen_validation():
    folder = registry.PIN.parent
    report = json.loads(registry.PIN.read_bytes())
    for name, key in (("selection", "selection_sha256"), ("manifest", "dataset_sha256")):
        raw = (folder / (name + ".json")).read_bytes().replace(b"\\r\\n", b"\\n")
        assert sha256(raw).hexdigest() == report[key]
    selection = json.loads((folder / "selection.json").read_bytes())
    active = load(DEFAULT)
    assert active
    assert selection["methods"] == active.methods
    for target, risk in active.risks.items():
        assert selection["selected"][target] == risk.model_dump(mode="json")
        comparison = selection["validation"]["risks"][target]
        assert comparison[risk.algorithm]["brier"] <= comparison["prevalence"]["brier"]
        assert comparison[risk.algorithm]["fpr"] <= 0.04
    assert report["releases"][0]["risks"]["degradation"]["leads"] == {"0": 58}


def test_projection_lags_censoring_and_horizon():
    rows = [(5 * i, (float(i), *NORMAL[1:])) for i in range(6)]
    x = project(rows, 25)
    assert x and len(x) == len(NAMES)
    assert x[:5] == (5, 4, 1, 0, 2.5) and x[6] == 0.2 and not x[-1]
    assert forecast(x, "latency_ms", "persistence", 5) == 5
    assert forecast(x, "latency_ms", "average", 10) == 2.5
    assert [forecast(x, "latency_ms", "seasonal", k) for k in (5, 10)] == [0, 1]
    assert project(rows, 20) is None and project(rows[1:], 25) is None
    assert project([*rows[:4], rows[3], rows[5]], 25) is None
    assert project([*rows[:5], (25, None)], 25) is None
    assert project([*rows[:5], (25, (float("nan"), *NORMAL[1:]))], 25) is None
    assert future(SLOW, [SLOW, SLOW], "degradation") is None
    assert future(NORMAL, [NORMAL], "degradation") is None
    assert future(NORMAL, [NORMAL, NORMAL], "degradation") == 0
    assert future(NORMAL, [SLOW, NORMAL], "degradation") == 5
    assert future(NORMAL, [NORMAL, SLOW], "degradation") == 10
    assert future(NORMAL, [NORMAL, (20, 0, 14, 30, 40)], "pressure") == 10


def test_artifacts_and_schema_fail_closed(tmp_path):
    book = ledger()
    bundle = load(DEFAULT)
    assert book and bundle
    card = book.releases[0]
    assert not load("../foreign")
    for body in (
        b"binary",
        b"x" * 65537,
        canonical(bundle.model_dump() | {"schema_id": "invalid"}),
        canonical(bundle.model_dump() | {"version": "foreign"}),
        canonical(bundle.model_dump() | {"features": NAMES[::-1]}),
    ):
        path = tmp_path / "trial"
        path.write_bytes(body)
        for c in (
            card,
            card.model_copy(update=dict(bytes=len(body), sha256=sha256(body).hexdigest())),
        ):
            with pytest.raises(ValueError):
                checked(path, c, book.dataset_sha256)
    with pytest.raises(ValueError):
        Risk(algorithm="tree", nodes=[(0, 2, 0, 1)])
    with pytest.raises(ValueError):
        Bundle.model_validate(bundle.model_dump() | dict(horizon=30))


def test_drift_maturity_warning_cooldown():
    bundle = load(DEFAULT)
    book = ledger()
    assert bundle and book
    ref = bundle.references["gateway"]["latency_ms"]
    assert shift([500.0] * 19, ref, "latency_ms").value is None
    assert shift([500.0] * 20, ref, "latency_ms").warning
    assert [warning(x, 0.45) for x in (0.44, 0.45, 0.65)] == ["normal", "elevated", "high"]
    assert not should_open(15, 0) and should_open(20, 0)
    points: list[Point] = []
    bundle.risks["pressure"] = Risk(algorithm="tree", nodes=[(-1, 0.92, -1, -1)], threshold=0.65)
    for i in range(27):
        points.append(predict(bundle, DEFAULT, "gateway", i * 5, NORMAL, points))
    assert all(r.risks["pressure"].opened == 25 for r in points[5:])
    assert predict(None, DEFAULT, "gateway", 135, NORMAL, points).status == "unavailable"
    assert (
        predict(bundle, DEFAULT, "gateway", 135, SLOW, points).risks["degradation"].state
        == "observed"
    )
    before = drift(points[:-1], "gateway", bundle, book)
    assert before[-1].count == 19 and before[-1].value is None
    after = drift(points, "gateway", bundle, book)
    assert after[-1].kind == "Brier" and after[-1].warning and after[-2].warning


def test_reversible_schema(native):
    settings, config = native
    command.upgrade(config, "0007_knowledge")
    db = create_db(settings.database)
    try:
        for action, rev in (
            (command.upgrade, "head"),
            (command.downgrade, "0007_knowledge"),
            (command.upgrade, "head"),
        ):
            action(config, rev)
            assert inspect(db).has_table("prediction_points") == (rev == "head")
            assert inspect(db).has_table("model_decisions") == (rev == "head")
    finally:
        db.dispose()


@pytest.mark.anyio
async def test_owner_lifecycle_and_audit(system: System, monkeypatch, tmp_path):
    c, issuer, db = system
    h, other = [auth(issuer.session()) for _ in range(2)]
    paths = []
    for who in (h, other):
        r = await c.post("/api/v1/workspaces", headers=who, json={"name": "Review"})
        paths.append("/api/v1/workspaces/" + r.json()["id"] + "/models")
    path = paths[0]
    expired = auth(issuer.session(exp=int(time()) - 1))
    assert (await c.get(path, headers=expired)).status_code == 401
    assert (await c.get(path, headers=other)).status_code == 404

    async def submit(action, rev, v=CANDIDATE, who=h):
        return await c.post(path, headers=who, json=dict(action=action, revision=rev, version=v))

    assert (await submit("promote", 0)).status_code == 409
    assert (await submit("validate", 0, who=other)).status_code == 404
    assert (await submit("validate", 0, "other")).status_code == 422
    with db.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO memberships(workspace_id,profile_id,role) "
                "SELECT :w,profile_id,'engineer' FROM memberships WHERE workspace_id=:other"
            ),
            {"w": path.split("/")[-2], "other": paths[1].split("/")[-2]},
        )
    for action, version in (("validate", CANDIDATE), ("promote", CANDIDATE), ("rollback", DEFAULT)):
        assert (await submit(action, 0, version, who=other)).status_code == 403
    assert not (await c.get(path, headers=other)).json()["can_manage"]
    assert (await c.get(path.replace("/models", "/audit-events"), headers=other)).status_code == 403
    assert (await submit("validate", 0)).json()["ledger"]["releases"][1]["status"] == "validated"
    assert (await submit("promote", 0)).status_code == 412
    with monkeypatch.context() as m:
        m.setattr(registry, "DIRECTORY", tmp_path)
        assert (await submit("promote", 1)).status_code == 409
        card = registry.ledger().releases[1]
        (tmp_path / (card.sha256 + ".json")).write_bytes(b"x" * card.bytes)
        assert (await submit("promote", 1)).status_code == 409
        assert (await c.get(path, headers=h)).json()["active"] == DEFAULT
    assert (await submit("promote", 1)).json()["active"] == CANDIDATE
    assert (await c.get(paths[1], headers=other)).json()["active"] == DEFAULT
    run = (await c.post(path.replace("/models", "/simulation-runs"), headers=h, json={})).json()
    query = {"service_id": "gateway", "run_id": run["id"]}
    assert (await c.get(path.replace("/models", "/predictions"), params=query, headers=h)).json()[
        "items"
    ][0]["version"] == CANDIDATE
    assert (await submit("rollback", 2, DEFAULT)).json()["active"] == DEFAULT
    past = (await c.get(path.replace("/models", "/predictions"), params=query, headers=h)).json()
    assert past["status"] == "stale" and past["items"][0]["version"] == CANDIDATE
    history = (await c.get(path, headers=h)).json()["history"]
    assert [r["action"] for r in history] == ["rollback", "promote", "validate"]
    with db.connect() as d:
        assert (
            d.scalar(
                text(
                    "SELECT count(*) FROM model_decisions m JOIN security_events a "
                    "ON m.workspace_id=a.workspace_id AND m.id=a.target_id "
                    "AND a.action='model.'||m.action"
                )
            )
            == 3
        )


@pytest.mark.anyio
async def test_scoped_capture_staleness_and_feedback(system: System, monkeypatch, tmp_path):
    c, issuer, engine = system
    h = auth(issuer.session())
    w = (await c.post("/api/v1/workspaces", headers=h, json={"name": "Prediction"})).json()["id"]
    base = "/api/v1/workspaces/" + w
    guest = (await c.post("/api/v1/demo-sessions")).json()
    g = {"Authorization": "Bearer " + guest["token"]}
    demo = "/api/v1/workspaces/" + guest["workspace_id"]
    for action, version in (("validate", CANDIDATE), ("promote", CANDIDATE), ("rollback", DEFAULT)):
        assert (
            await c.post(
                demo + "/models", headers=g, json=dict(action=action, version=version, revision=0)
            )
        ).status_code == 403
    state = (await c.get(demo + "/models", headers=g)).raise_for_status().json()
    assert not state["can_manage"] and not state["history"] and state["active"] == DEFAULT
    run = (await c.post(base + "/simulation-runs", headers=h, json={"pattern": "burst"})).json()
    rid = run["id"]
    path = base + "/predictions"
    scope = dict(service_id="gateway", run_id=rid)

    async def read():
        return (await c.get(path, headers=h, params=scope)).raise_for_status().json()

    assert (await read())["status"] == "insufficient"
    assert (await c.get(path, params=scope, headers=g)).status_code == 404
    assert (await c.get(demo + "/predictions", params=scope, headers=g)).status_code == 404
    for invalid in (
        dict(before=-2),
        dict(service_id="../"),
        dict(seed=42),
        dict(run_id=str(uuid4())),
    ):
        assert (await c.get(path, params=scope | invalid, headers=h)).status_code in (404, 422)
    for _ in range(27):
        with engine.begin() as db:
            db.execute(text("UPDATE simulation_runs SET last_tick=0 WHERE id=:r"), {"r": rid})
        run = (
            (
                await c.post(
                    base + "/simulation-runs/" + rid,
                    headers=h,
                    json=dict(action="tick", version=run["version"]),
                )
            )
            .raise_for_status()
            .json()
        )
    result = await read()
    assert result["status"] == "scored" and result["next_before"] and result["shifts"]
    items = result["items"]
    assert len(items) == 24 and len(items[0]["forecasts"]) == 2
    assert (await read())["items"] == items
    at = next(p["at"] for p in items if p["risks"].get("pressure", {}).get("opened") == p["at"])
    body = scope | dict(at=at, verdict="false_alarm")
    for who, code in ((g, 404), (h, 200), (h, 409)):
        assert (await c.post(path + "/feedback", headers=who, json=body)).status_code == code
    assert any(p["feedback"] == "false_alarm" for p in (await read())["items"])
    with monkeypatch.context() as m:
        m.setattr(registry, "DIRECTORY", tmp_path)
        assert (await read())["status"] == "unavailable"
    assert (await read())["status"] == "scored"
    monkeypatch.setattr("app.api.v1.prediction.time", lambda: time() + 31)
    assert (await read())["status"] == "stale"
