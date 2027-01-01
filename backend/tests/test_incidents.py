import asyncio
from time import time
from uuid import uuid4

import pytest
from sqlalchemy import text
from test_identity import System, auth

from app.identity.access import maintain

pytest_plugins = ["test_identity"]


async def guest(client):
    data = (await client.post("/api/v1/demo-sessions")).raise_for_status().json()
    return "/api/v1/workspaces/" + data["workspace_id"], {
        "Authorization": "Bearer " + data["token"]
    }


def manual_input():
    return dict(
        request_key=str(uuid4()),
        title="Checkout timeout",
        description="Three delayed checkout calls",
        severity="high",
        service="checkout",
    )


@pytest.mark.anyio
async def test_activity_is_scoped_deduplicated_and_minimal(system: System):
    client, _, _ = system
    base, headers = await guest(client)
    _, other = await guest(client)
    queue = base + "/environments/commerce/incidents"
    feed = queue + "/activity"
    body = {**manual_input(), "severity": "critical"}
    for _ in range(2):
        response = await client.post(queue, headers=headers, json=body)
        assert response.status_code == 201
    notices = (await client.get(feed, headers=headers)).raise_for_status().json()
    assert len(notices) == 1
    assert notices[0]["incident"] == response.json()["id"]
    assert notices[0]["severity"] == "critical"
    assert "description" not in notices[0]
    assert (await client.get(feed)).status_code == 401
    assert (await client.get(feed, headers=other)).status_code in (403, 404)
    denied = feed.replace("commerce", "application")
    assert (await client.get(denied, headers=headers)).status_code == 403


@pytest.mark.anyio
async def test_manual_history_authorization_and_atomicity(system: System):
    c, issuer, engine = system
    owner, peer, outsider = [auth(issuer.session()) for _ in range(3)]
    w = (await c.post("/api/v1/workspaces", headers=owner, json={"name": "Response team"})).json()[
        "id"
    ]
    base = "/api/v1/workspaces/" + w
    url = base + "/environments/commerce/incidents"
    code = (await c.post(base + "/members", headers=owner, json={"role": "engineer"})).json()[
        "code"
    ]
    await c.post("/api/v1/invitations/accept", headers=peer, json={"code": code})
    pid = (await c.get("/api/v1/me", headers=peer)).json()["id"]
    data = manual_input()
    both = await asyncio.gather(*(c.post(url, headers=owner, json=data) for _ in range(2)))
    assert all(r.status_code == 201 for r in both)
    i = both[0].json()
    assert i == both[1].json()
    assert (
        await c.post(url, headers=owner, json={**data, "title": "Different symptom"})
    ).status_code == 409
    path = url + "/" + i["id"]

    async def edit(rev, kind, **fields):
        return await c.post(
            path + "/commands",
            headers=owner,
            json=dict(revision=rev, change=dict(kind=kind, **fields)),
        )

    for suffix in ("", "/report", "/timeline", "/context", "/resolution"):
        assert (await c.get(path + suffix, headers=outsider)).status_code == 404
        assert (
            await c.get(path.replace("/commerce/", "/application/") + suffix, headers=owner)
        ).status_code == 404
        assert (await c.get(path + suffix)).status_code == 401
    assert (
        await edit(1, "transition", destination="resolved", reason="Premature resolution")
    ).status_code == 409
    assert (
        await edit(1, "assignment", owner=str(uuid4()), reason="Scope check")
    ).status_code == 422
    assert (await edit(1, "note", reason="api_key=example")).status_code == 422
    assert (await edit(1, "note", reason="a" * 513)).status_code == 422
    race = await asyncio.gather(
        *(
            edit(1, "transition", destination="acknowledged", reason="On call reviewing")
            for _ in range(2)
        )
    )
    assert sorted(r.status_code for r in race) == [200, 412]
    assert (await edit(2, "assignment", owner=pid, reason="Checkout on call")).json()["incident"][
        "owner"
    ] == pid
    assert (
        await edit(3, "assignment", owner="self", reason="Handover accepted")
    ).status_code == 200
    assert (await edit(4, "assignment", owner=None, reason="Shift ended")).status_code == 200
    assert (
        await edit(5, "severity", severity="medium", reason="Limited to checkout")
    ).status_code == 200
    assert (await edit(6, "tags", tags=["checkout", "latency"])).status_code == 200
    await c.patch(base + "/members/" + pid, headers=owner, json={"role": "viewer"})
    for route, body in (
        (url, data),
        (path + "/commands", dict(revision=7, change=dict(kind="note", reason="Viewer note"))),
    ):
        assert (await c.post(route, headers=peer, json=body)).status_code == 403
    assert (await c.get(path, headers=peer)).json()["transitions"] == []
    assert (await c.get(path + "/context", headers=peer)).json()["mode"] == "stored evidence"
    assert (await c.get(path + "/report", headers=peer)).status_code == 403
    assert (await c.get(path + "/resolution", headers=peer)).status_code == 403
    assert (await edit(7, "assignment", owner=pid, reason="Viewer ineligible")).status_code == 422
    assert (
        await edit(7, "transition", destination="investigating", reason="Inspecting checkout")
    ).status_code == 200
    with engine.begin() as db:
        db.exec_driver_sql(
            "CREATE TRIGGER deny_note BEFORE INSERT ON security_events "
            "WHEN NEW.action='incident.note' BEGIN SELECT RAISE(ABORT,'fixture'); END"
        )
    assert (await edit(8, "note", reason="Inert operator text")).status_code == 500
    with engine.begin() as db:
        db.exec_driver_sql("DROP TRIGGER deny_note")
        assert db.scalar(text("SELECT max(revision) FROM incident_events")) == 8
    assert (await c.get(path + "/resolution", headers=owner)).json()["state"] == "manual_required"
    assert (
        await edit(8, "transition", destination="resolved", reason="No verification yet")
    ).status_code == 409
    assert (
        await edit(
            8,
            "response",
            title="Checked checkout",
            service="checkout",
            reason="Observed successful calls",
            outcome="verified by operator",
        )
    ).status_code == 200
    assert (await c.get(path + "/resolution", headers=owner)).json()["state"] == "verified"
    result = (
        await edit(9, "transition", destination="resolved", reason="Operator checked recovery")
    ).json()["incident"]
    analytics = (await c.get(url + "/analytics", headers=owner)).json()
    assert analytics["resolve"]["count"] == 1
    assert analytics["resolve"]["mean_seconds"] == result["resolved"] - result["created"]
    assert (
        await edit(10, "transition", destination="investigating", reason="Timeout returned")
    ).status_code == 200
    analytics = (await c.get(url + "/analytics", headers=owner)).json()
    assert analytics["reopened"] == 1 and analytics["resolve"]["mean_seconds"] is None
    assert (await c.get(path + "/resolution", headers=owner)).json()["state"] == "manual_required"
    for revision in range(11, 22):
        assert (
            await edit(revision, "note", reason="Checking remaining evidence")
        ).status_code == 200
    first = (await c.get(path + "/timeline", headers=owner)).json()
    rest = (
        await c.get(path + "/timeline", headers=owner, params={"after": first["next_after"]})
    ).json()
    entries = first["items"] + rest["items"]
    assert [r["revision"] for r in entries] == list(range(1, 23))
    with engine.connect() as db:
        receipts = set(
            db.execute(
                text("SELECT request_id,action FROM security_events WHERE target_id=:i"),
                {"i": i["id"]},
            )
        )
        assert all((e["request_id"], "incident." + e["kind"]) in receipts for e in entries)
    exported = (await c.get(path + "/report", headers=owner)).raise_for_status()
    assert len(exported.json()["history"]) == 22 and pid not in exported.text
    for q, count in (
        (
            {
                "search": i["reference"],
                "service": "checkout",
                "status": "investigating",
                "severity": "medium",
            },
            1,
        ),
        ({"search": "%"}, 0),
        ({"offset": 20}, 0),
    ):
        assert len((await c.get(url, params=q, headers=owner)).json()["items"]) == count
    with engine.begin() as db:
        db.execute(
            text("UPDATE incidents SET created=:expired"), {"expired": int(time()) - 91 * 86400}
        )
        maintain(db)
        assert not db.scalar(text("SELECT count(*) FROM incident_events"))


@pytest.mark.anyio
async def test_correlated_incident_decisions_and_retention(system: System):
    c, _, engine = system
    base, h = await guest(c)
    _, other = await guest(c)
    url = base + "/environments/commerce/incidents"
    app_url = url.replace("/commerce/", "/application/")
    assert (await c.get(app_url, headers=h)).status_code == 403
    assert (await c.get(url, headers=other)).status_code == 404
    run = (await c.post(base + "/simulation-runs", headers=h, json={"seed": 42})).json()
    rid = run["id"]

    async def advance(action, **extra):
        nonlocal run
        if action == "tick":
            with engine.begin() as db:
                db.execute(text("UPDATE simulation_runs SET last_tick=0 WHERE id=:r"), {"r": rid})
        run = (
            (
                await c.post(
                    base + "/simulation-runs/" + rid,
                    headers=h,
                    json={"action": action, "version": run["version"], **extra},
                )
            )
            .raise_for_status()
            .json()
        )

    assert (await c.get(url, headers=h)).json()["items"] == []
    await advance("fault", scenario="database_pool_exhaustion", duration=10)
    (i,) = (await c.get(url, headers=h)).json()["items"]
    path = url + "/" + i["id"]

    async def edit(kind, status=200, **fields):
        revision = (await c.get(path, headers=h)).json()["incident"]["revision"]
        r = await c.post(
            path + "/commands",
            headers=h,
            json=dict(revision=revision, change=dict(kind=kind, **fields)),
        )
        assert r.status_code == status, r.text
        return r.json()

    first = (await c.get(path, headers=h)).json()["latest_snapshot"]
    assert first["group"]["candidates"][0]["service"] == "database" and first["model_version"]
    assert first["potential_paths"] and first["span_ids"] and first["recovery"] == "incomplete"
    await advance("tick")
    assert [r["id"] for r in (await c.get(url, headers=h)).json()["items"]] == [i["id"]]
    await edit("transition", destination="acknowledged", reason="Taking incident")
    await edit("assignment", owner="self", reason="Demo on call")
    await edit("transition", destination="investigating", reason="Reviewing spans")
    snap = await edit("snapshot")
    rev = snap["snapshot_revision"]
    assert snap["latest_snapshot"]["end_us"] > first["end_us"]
    await edit(
        "assessment",
        422,
        snapshot=rev,
        decision="accepted",
        service="absent",
        reason="Missing candidate",
    )
    for decision in ("accepted", "rejected", "unknown"):
        await edit(
            "assessment",
            snapshot=rev,
            decision=decision,
            service=None if decision == "unknown" else "database",
            reason="Investigated the sampled database calls",
        )
    await edit("note", reason="<b>Literal investigation note</b>")
    await edit(
        "response",
        service="database",
        title="Review pool saturation",
        outcome="operator-reported",
        reason="Reviewed connection measurements",
    )
    await edit("transition", destination="mitigating", reason="Checking next intervals")
    await edit("transition", 409, destination="resolved", reason="Active faults remain")
    await advance("restore")
    await edit("transition", 409, destination="resolved", reason="One healthy tick only")
    await advance("tick")
    resolved = await edit(
        "transition",
        destination="resolved",
        reason="Both complete healthy intervals corroborate recovery",
    )
    assert resolved["latest_snapshot"]["recovery"] == "verified"
    review = dict(
        summary="Database calls delayed",
        contributing_factors="Pool saturation observed",
        lessons="Inspect caller errors",
        follow_up="Review pool limits",
    )
    for stage in ("draft", "final"):
        await edit("postmortem", stage=stage, **review)
    await edit("transition", destination="closed", reason="Review finalized")
    todo = await edit(
        "follow_up", owner="self", title="Review pool alert", reason="Check threshold with on call"
    )
    task = todo["pending_actions"][0]["revision"]
    done = await edit("completed", action_revision=task, reason="Threshold review recorded")
    assert done["pending_actions"] == [] and done["postmortem"]["payload"]["stage"] == "final"
    await edit("completed", 409, action_revision=task, reason="Duplicate completion")
    await edit("transition", 409, destination="investigating", reason="Terminal state")
    with engine.begin() as db:
        db.execute(text("DELETE FROM telemetry_events WHERE run_id=:r"), {"r": rid})
    entries = (await c.get(path + "/timeline", headers=h)).json()["items"]
    assert entries[0]["payload"]["snapshot"] == first
    assert [e["payload"]["decision"] for e in entries if e["kind"] == "assessment"] == [
        "accepted",
        "rejected",
        "unknown",
    ]
    assert (await c.get(path + "/report", headers=h)).json()["incident"]["closed"] is not None


@pytest.mark.anyio
async def test_stopped_fault_is_not_recovery(system: System):
    c, _, _ = system
    base, h = await guest(c)
    run = (await c.post(base + "/simulation-runs", headers=h, json={"seed": 21})).json()
    action = base + "/simulation-runs/" + run["id"]
    for cmd in (dict(action="fault", scenario="database_pool_exhaustion"), dict(action="stop")):
        run = (
            (await c.post(action, headers=h, json={"version": run["version"], **cmd}))
            .raise_for_status()
            .json()
        )
    url = base + "/environments/commerce/incidents"
    (i,) = (await c.get(url, headers=h)).json()["items"]
    path = url + "/" + i["id"] + "/commands"
    for dst in ("acknowledged", "investigating", "resolved"):
        response = await c.post(
            path,
            headers=h,
            json={
                "revision": i["revision"],
                "change": {
                    "kind": "transition",
                    "destination": dst,
                    "reason": "Checking stopped traffic",
                },
            },
        )
        if dst == "resolved":
            assert response.status_code == 409
            check = (await c.get(url + "/" + i["id"] + "/resolution", headers=h)).json()
            assert check["state"] == "incomplete" and check["run_state"] == "stopped"
            assert response.headers["x-incident-reason"] == "incomplete"
        else:
            i = response.raise_for_status().json()["incident"]


@pytest.mark.anyio
async def test_delayed_resolution_checks_both_receipts_and_original_run(
    system: System, monkeypatch
):
    client, _, engine = system
    base, headers = await guest(client)
    _, stranger = await guest(client)
    runs = base + "/simulation-runs"
    run = (await client.post(runs, headers=headers, json={"seed": 42})).json()
    run_path = runs + "/" + run["id"]
    clock = int(time())
    for module in (
        "incidents.evidence",
        "incidents.workflow",
        "telemetry.storage",
        "telemetry.simulator",
    ):
        monkeypatch.setattr("app." + module + ".time", lambda: clock)

    async def advance(action, **kwargs):
        nonlocal run, clock
        clock += 6
        run = (
            (
                await client.post(
                    run_path,
                    headers=headers,
                    json={"action": action, "version": run["version"], **kwargs},
                )
            )
            .raise_for_status()
            .json()
        )

    await advance("fault", scenario="database_pool_exhaustion")
    url = base + "/environments/commerce/incidents"
    (incident,) = (await client.get(url, headers=headers)).json()["items"]
    path = url + "/" + incident["id"]
    check = path + "/resolution"
    assert (await client.get(check, headers=headers)).status_code == 409
    assert (await client.get(check, headers=stranger)).status_code == 404

    async def transition(rev, dst, status=200):
        response = await client.post(
            path + "/commands",
            headers=headers,
            json={
                "revision": rev,
                "change": {
                    "kind": "transition",
                    "destination": dst,
                    "reason": "Check scoped recovery",
                },
            },
        )
        assert response.status_code == status
        return response

    await transition(1, "acknowledged")
    await transition(2, "investigating")
    await advance("restore")
    assert (await client.get(check, headers=headers)).json()["state"] == "incomplete"
    await advance("tick")
    verified = (await client.get(check, headers=headers)).json()
    assert verified["state"] == "verified" and verified["valid_until"] == clock + 24
    await transition(3, "resolved", 412)
    await transition(4, "mitigating")
    await advance("pause")
    clock += 900
    stale = (await client.get(check, headers=headers)).json()
    assert stale["run_state"] == "paused" and stale["state"] == "stale"
    rejection = await transition(5, "resolved", 409)
    assert rejection.headers["x-incident-reason"] == "stale"
    captured = (
        (
            await client.post(
                path + "/commands",
                headers=headers,
                json={"revision": 5, "change": {"kind": "snapshot"}},
            )
        )
        .raise_for_status()
        .json()
    )
    assert captured["latest_snapshot"]["recovery"] == "stale"
    await transition(6, "investigating")
    await advance("resume")
    await advance("tick")
    assert (await client.get(check, headers=headers)).json()["state"] == "stale"
    await advance("tick")
    ready = (await client.get(check, headers=headers)).json()
    assert ready["state"] == "verified" and ready["revision"] == 7
    with engine.begin() as db:
        db.execute(
            text(
                "DELETE FROM telemetry_events WHERE run_id=:r AND type='health' "
                "AND service_id='database' AND received_at=:now"
            ),
            {"r": run["id"], "now": clock},
        )
    assert (await transition(7, "resolved", 409)).headers["x-incident-reason"] == "incomplete"
    await advance("tick")
    await advance("tick")
    assert (await transition(7, "resolved")).json()["latest_snapshot"]["recovery"] == "verified"
    await advance("stop")
    await client.post(runs, headers=headers, json={"seed": 44})
    await transition(8, "investigating")
    clock += 60
    prior = (await client.get(check, headers=headers)).json()
    assert prior["run_state"] == "stopped" and prior["state"] == "stale"
    await transition(9, "resolved", 409)
    events = (await client.get(path + "/timeline", headers=headers)).json()["items"]
    assert events[5]["payload"]["snapshot"] == captured["latest_snapshot"]
    assert events[3]["payload"]["snapshot"]["recovery"] == "verified"


@pytest.mark.anyio
async def test_evidence_deadline_is_retryable_and_rolls_back(system: System, monkeypatch):
    client, _, _ = system
    base, headers = await guest(client)
    runs = base + "/simulation-runs"
    run = (await client.post(runs, headers=headers, json={"seed": 42})).json()
    await client.post(
        runs + "/" + run["id"],
        headers=headers,
        json={"action": "fault", "version": run["version"], "scenario": "database_pool_exhaustion"},
    )
    url = base + "/environments/commerce/incidents"
    (incident,) = (await client.get(url, headers=headers)).json()["items"]
    path = url + "/" + incident["id"]
    body = {"revision": 1, "change": {"kind": "snapshot"}}
    with monkeypatch.context() as patch:
        times = iter([0.0, 3.0])
        patch.setattr("app.api.v1.investigation.monotonic", lambda: next(times, 3.0))
        failed = await client.post(path + "/commands", headers=headers, json=body)
    assert failed.status_code == 503
    assert failed.headers["x-incident-reason"] == "query_timeout"
    assert failed.headers["x-request-id"]
    retry = await client.post(path + "/commands", headers=headers, json=body)
    assert retry.raise_for_status().json()["incident"]["revision"] == 2


@pytest.mark.anyio
async def test_snapshot_quota_and_missing_source(system: System):
    client, _, engine = system
    base, headers = await guest(client)
    runs = base + "/simulation-runs"
    run = (await client.post(runs, headers=headers, json={"seed": 73})).json()
    await client.post(
        runs + "/" + run["id"],
        headers=headers,
        json={"version": run["version"], "action": "fault", "scenario": "database_pool_exhaustion"},
    )
    url = base + "/environments/commerce/incidents"
    (item,) = (await client.get(url, headers=headers)).json()["items"]
    path = url + "/" + item["id"]
    original = (await client.get(path, headers=headers)).json()["latest_snapshot"]
    with engine.begin() as db:
        db.execute(text("DELETE FROM detection_points WHERE run_id=:r"), {"r": run["id"]})
    for revision in range(1, 14):
        result = await client.post(
            path + "/commands",
            headers=headers,
            json={"revision": revision, "change": {"kind": "snapshot"}},
        )
        if revision == 13:
            assert result.status_code == 429
        else:
            newer = result.raise_for_status().json()["latest_snapshot"]
            assert newer["group"] is None and newer["recovery"] == "unavailable"
    stored = (await client.get(path + "/timeline", headers=headers)).json()["items"]
    assert len(stored) == 13 and stored[0]["payload"]["snapshot"] == original


@pytest.mark.anyio
async def test_membership_demotion_releases_assignment(system: System):
    client, issuer, _ = system
    owner, peer = [auth(issuer.session()) for _ in range(2)]
    base = (
        "/api/v1/workspaces/"
        + (
            await client.post(
                "/api/v1/workspaces", headers=owner, json={"name": "Membership tests"}
            )
        ).json()["id"]
    )
    code = (await client.post(base + "/members", headers=owner, json={"role": "engineer"})).json()[
        "code"
    ]
    await client.post("/api/v1/invitations/accept", headers=peer, json={"code": code})
    pid = (await client.get("/api/v1/me", headers=peer)).json()["id"]
    url = base + "/environments/commerce/incidents"
    i = (await client.post(url, headers=owner, json=manual_input())).json()
    path = url + "/" + i["id"]
    await client.post(
        path + "/commands",
        headers=peer,
        json={
            "revision": 1,
            "change": {"kind": "assignment", "owner": "self", "reason": "Taking responsibility"},
        },
    )
    assert (
        await client.patch(base + "/members/" + pid, headers=owner, json={"role": "viewer"})
    ).status_code == 204
    after = (await client.get(path, headers=peer)).json()
    assert after["incident"]["owner"] is None and after["transitions"] == []
    history = (await client.get(path + "/timeline", headers=peer)).json()["items"]
    assert history[-1]["payload"]["previous"] == pid and history[-1]["revision"] == 3


@pytest.mark.anyio
async def test_late_log_only_changes_new_snapshot(system: System):
    client, _, engine = system
    base, headers = await guest(client)
    runs = base + "/simulation-runs"
    run = (await client.post(runs, headers=headers, json={"seed": 42})).json()
    await client.post(
        runs + "/" + run["id"],
        headers=headers,
        json={"action": "fault", "scenario": "database_pool_exhaustion", "version": run["version"]},
    )
    url = base + "/environments/commerce/incidents"
    (item,) = (await client.get(url, headers=headers)).json()["items"]
    path = url + "/" + item["id"]
    detail = (await client.get(path, headers=headers)).json()
    log_id = detail["latest_snapshot"]["group"]["candidates"][0]["signal"]["log_id"]
    assert log_id
    # A fixture delays the existing redacted log. The commerce adapter has no public import.
    with engine.begin() as db:
        delayed = dict(
            db.execute(text("SELECT * FROM telemetry_events WHERE event_id=:id"), {"id": log_id})
            .mappings()
            .one()
        )
        db.execute(text("DELETE FROM telemetry_events WHERE event_id=:id"), {"id": log_id})

    async def capture(revision):
        r = await client.post(
            path + "/commands",
            headers=headers,
            json={"revision": revision, "change": {"kind": "snapshot"}},
        )
        return r.raise_for_status().json()["latest_snapshot"]

    missing = await capture(1)
    assert missing["group"]["candidates"][0]["signal"]["log_id"] is None
    with engine.begin() as db:
        columns = list(delayed)
        assert all(c.isidentifier() for c in columns)
        db.execute(
            text(
                "INSERT INTO telemetry_events ("
                + ",".join(columns)
                + ") VALUES ("
                + ",".join(":" + c for c in columns)
                + ")"
            ),
            delayed,
        )
    fresh = await capture(2)
    assert fresh["end_us"] == missing["end_us"]
    assert fresh["group"]["candidates"][0]["signal"]["log_id"] == log_id
    history = (await client.get(path + "/timeline", headers=headers)).json()["items"]
    assert history[1]["payload"]["snapshot"] == missing


@pytest.mark.anyio
async def test_m5_abstention_stays_unpromoted(system: System, monkeypatch):
    from app.investigation.correlation import Signal

    client, _, _ = system
    base, headers = await guest(client)
    run = (await client.post(base + "/simulation-runs", headers=headers, json={"seed": 61})).json()

    def weak_frames(db, wid, rid, args):
        start = run["started"]
        frames = {
            at: [
                Signal(
                    service="user",
                    at=at,
                    event_id=str(uuid4()),
                    trace=None,
                    score=0.7,
                    threshold=0.65,
                    error_pct=0,
                    latency_ms=20,
                    saturated=False,
                )
            ]
            for at in (start, start + 5)
        }
        return frames, set(frames)

    # Inject two unsupported M4 anomalies at the signal boundary and use the real M5 ranker.
    monkeypatch.setattr("app.incidents.evidence.signals", weak_frames)
    monkeypatch.setattr("app.api.v1.investigation.signals", weak_frames)
    response = await client.post(
        base + "/simulation-runs/" + run["id"],
        headers=headers,
        json={"action": "fault", "scenario": "api_timeout", "version": run["version"]},
    )
    response.raise_for_status()
    analysis = (
        await client.get(base + "/investigation", headers=headers, params={"run_id": run["id"]})
    ).json()
    assert analysis["groups"][0]["state"] == "insufficient"
    assert (await client.get(base + "/environments/commerce/incidents", headers=headers)).json()[
        "items"
    ] == []
