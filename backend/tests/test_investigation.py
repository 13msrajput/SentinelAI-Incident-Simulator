from datetime import UTC, datetime, timedelta
from time import time
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import text
from test_identity import System, auth

from app.api.v1.investigation import capacity
from app.investigation.correlation import Signal, correlate
from app.investigation.graph import Edge, build_graph, reverse_paths
from app.investigation.traces import analyze_trace
from app.telemetry.models import Event

pytest_plugins = ["test_identity"]


def test_investigation_admission_releases_capacity():
    a, b = capacity(), capacity()
    try:
        next(a)
        next(b)
        with pytest.raises(HTTPException) as denied:
            next(capacity())
        assert denied.value.status_code == 429
    finally:
        a.close()
        b.close()
    new = capacity()
    next(new)
    new.close()


@pytest.mark.anyio
async def test_reused_trace_id_and_retention(system: System):
    c, issuer, engine = system
    owner = auth(issuer.session())
    trace = uuid4().hex
    ids = []
    for name in ("First", "Second"):
        wid = (await c.post("/api/v1/workspaces", headers=owner, json={"name": name})).json()["id"]
        base = "/api/v1/workspaces/" + wid
        row = span(wid, trace, 1, None, 0, 10)
        row.payload.operation = name
        assert (
            await c.post(
                base + "/telemetry/batches",
                headers=owner,
                json={"events": [row.model_dump(mode="json")]},
            )
        ).status_code == 200
        ids.append(str(row.event_id))
    url = base + "/investigation"
    q = {"environment_id": "application"}
    item = (await c.get(url + "/traces/" + trace, headers=owner, params=q)).json()
    assert [s["operation"] for s in item["spans"]] == ["Second"]
    assert (await c.get(url + "/evidence/" + ids[0], headers=owner, params=q)).status_code == 404
    with engine.begin() as db:
        db.execute(
            text("UPDATE telemetry_events SET occurred_us=:old WHERE event_id=:id"),
            {"id": ids[1], "old": int((time() - 8 * 86400) * 1e6)},
        )
    assert (await c.get(url + "/traces/" + trace, headers=owner, params=q)).status_code == 404
    assert (await c.get(url + "/evidence/" + ids[1], headers=owner, params=q)).status_code == 404


def span(wid, trace, number, parent, start, length, service="sentinel-api"):
    return Event.model_validate(
        dict(
            event_id=uuid4(),
            workspace_id=wid,
            environment_id="application",
            trace_id=trace,
            span_id=f"{number:016x}",
            service_id=service,
            occurred_at=datetime.now(UTC).replace(microsecond=0)
            - timedelta(seconds=5)
            + timedelta(milliseconds=start),
            payload=dict(
                type="span",
                status="error" if parent else "ok",
                duration_ms=length,
                parent_span_id=f"{parent:016x}" if parent else None,
                operation=service + ".call",
            ),
        )
    )


def test_cycle_disconnected_unknown_and_bounded_reverse_paths():
    observed = Edge(caller="a", dependency="b", samples=2)
    graph = build_graph(
        {"a": ("b", "b"), "b": ("c",), "c": ("a",)},
        {"a": ("healthy", 1)},
        [observed],
        ["a", "b", "c", "alone"],
        0,
        31_000_000,
    )
    assert len(graph.edges) == 3 and graph.edges[0].samples == 2 and graph.edges[0].declared
    assert [(n.service, n.state) for n in graph.nodes][:2] == [("a", "stale"), ("alone", "unknown")]
    assert reverse_paths(graph.edges, "c", 1) == {"b": ["c", "b"]}
    assert reverse_paths(graph.edges, "c") == {"b": ["c", "b"], "a": ["c", "b", "a"]}
    assert reverse_paths(graph.edges, "alone") == {}


def test_parallel_and_sequential_attribution_and_partial_state():
    w, t = uuid4(), uuid4().hex
    # Root 0..100, A 10..50, B 30..70, nested C 35..55, sequential D 75..90.
    items = [
        span(w, t, *v)
        for v in [(1, None, 0, 100), (2, 1, 10, 40), (3, 1, 30, 40), (4, 3, 35, 20), (5, 1, 75, 15)]
    ]
    start = datetime(2026, 1, 1, tzinfo=UTC)
    for s, offset in zip(items, [0, 10, 30, 35, 75], strict=True):
        s.occurred_at = start + timedelta(milliseconds=offset)
    result = analyze_trace(t, list(reversed(items)), [], [])
    assert result.state == "timing estimate" and result.duration_us == 100000
    assert [(s.self_us, s.contribution_us) for s in result.spans] == [
        (25000, 25000),
        (40000, 20000),
        (20000, 20000),
        (20000, 20000),
        (15000, 15000),
    ]
    assert sum(s.contribution_us for s in result.spans) == 100000
    for bad, issue in (
        (items[1:], "Missing parent"),
        (items + [items[-1]], "Duplicate span identity"),
    ):
        trace = analyze_trace(t, bad, [], [])
        assert issue in trace.issues and all(s.contribution_us is None for s in trace.spans)
    items[0].payload.parent_span_id = items[1].span_id
    assert "Parent cycle" in analyze_trace(t, items, [], []).issues
    items[0].payload.parent_span_id = None
    items[2].occurred_at = start - timedelta(milliseconds=10)
    assert "Child outside parent interval" in analyze_trace(t, items, [], []).issues
    with pytest.raises(ValueError):
        analyze_trace(t, [items[0]] * 257, [], [])


def test_independent_faults_recovery_uncertainty_and_replay():
    def hit(service, trace, at):
        return Signal(
            service=service,
            at=at,
            event_id=f"{at}/{service}",
            trace=trace,
            score=0.8,
            threshold=0.65,
            error_pct=18,
            latency_ms=150,
            saturated=False,
            span_error=True,
        )

    edges = [Edge(caller="a", dependency="b"), Edge(caller="b", dependency="c")]
    first = [hit("a", "one", 10), hit("b", "one", 10), hit("c", "two", 10)]
    frames = {10: first, 15: [hit("a", "three", 15), hit("b", "three", 15)], 20: [], 25: []}
    groups = correlate(frames, edges, set(frames))
    assert [g.services for g in groups] == [["a", "b"], ["c"]]
    assert groups[0].candidates[0].service == "b" and groups[0].recovered == 25
    assert groups[1].recovered == 20
    assert groups == correlate({**frames, 10: list(reversed(first))}, edges, set(frames))
    tied = correlate({10: first[:2]}, edges + [Edge(caller="b", dependency="a")], {10})
    assert tied[0].state == "uncertain" and tied[0].candidates[0].conflict
    weak = hit("a", "one", 10).model_copy(update={"error_pct": 0, "span_error": False})
    assert correlate({10: [weak]}, edges, {10}) == []
    assert (
        correlate({10: [weak], 15: [weak.model_copy(update={"at": 15})]}, edges, {10, 15})[0].state
        == "insufficient"
    )
    assert correlate({10: first[:2], 15: [], 20: []}, edges, {10})[0].recovered is None


@pytest.mark.anyio
@pytest.mark.parametrize(
    "scenario,origin", [("database_pool_exhaustion", "database"), ("memory_pressure", "product")]
)
async def test_investigation_scoped_journey(system: System, scenario, origin):
    client, _, _ = system
    a, b = [(await client.post("/api/v1/demo-sessions")).json() for _ in range(2)]
    h = {"Authorization": "Bearer " + a["token"]}
    other = {"Authorization": "Bearer " + b["token"]}
    path = "/api/v1/workspaces/" + a["workspace_id"]
    run = (await client.post(path + "/simulation-runs", headers=h, json={"seed": 42})).json()
    q = {"run_id": run["id"]}
    inv = path + "/investigation"
    initial = (await client.get(inv, headers=h, params=q)).raise_for_status().json()
    assert initial["groups"] == []
    assert sum(e["samples"] for e in initial["graph"]["edges"]) == 10
    assert any(e["declared"] and not e["samples"] for e in initial["graph"]["edges"])
    action = path + "/simulation-runs/" + run["id"]
    run = (
        await client.post(
            action,
            headers=h,
            json={"version": run["version"], "action": "fault", "scenario": scenario},
        )
    ).json()
    snap = (await client.get(inv, headers=h, params=q)).raise_for_status().json()
    chosen = snap["groups"][0]["candidates"][0]
    assert chosen["service"] == origin and chosen["signal"]["span_error"] and chosen["paths"]
    historical = {**q, "until_us": snap["graph"]["end_us"]}
    trace = inv + "/traces/" + chosen["signal"]["trace"]
    metric = inv + "/evidence/" + chosen["signal"]["event_id"]
    log = inv + "/evidence/" + chosen["signal"]["log_id"]
    for target in (inv, inv + "/impact/" + origin, inv + "/traces", trace, metric, log):
        assert (await client.get(target, headers=other, params=q)).status_code == 404
        assert (
            await client.get(target, headers=h, params={**q, "environment_id": "application"})
        ).status_code == 403
        assert (
            await client.get(target, headers=h, params={"run_id": str(uuid4())})
        ).status_code == 404
        assert (await client.get(target, params=q)).status_code == 401
    assert (await client.get(metric, headers=h, params=q)).json()["service_id"] == origin
    assert (await client.get(log, headers=h, params=q)).json()["severity"] == "error"
    trace_data = (await client.get(trace, headers=h, params=q)).raise_for_status().json()
    assert trace_data["state"] == "timing estimate" and len(trace_data["spans"]) == 11
    assert chosen["signal"]["event_id"] in trace_data["anomalies"]
    await client.post(action, headers=h, json={"version": run["version"], "action": "restore"})
    impact = (await client.get(inv + "/impact/" + origin, headers=h, params=q)).json()
    assert impact["paths"]["gateway"][0] == origin and set(impact["states"].values()) == {"healthy"}
    past = (await client.get(inv + "/impact/" + origin, headers=h, params=historical)).json()
    assert set(past["states"].values()) == {"degraded"}
    assert (await client.get(inv, headers=h, params={**q, "until_us": 1})).status_code == 422


@pytest.mark.anyio
async def test_imported_trace_paging_and_partial_parent(system: System):
    c, issuer, _ = system
    h = auth(issuer.session())
    wid = (await c.post("/api/v1/workspaces", headers=h, json={"name": "Trace audit"})).json()["id"]
    base = "/api/v1/workspaces/" + wid
    tr = uuid4().hex
    samples = [span(wid, uuid4().hex, 1, None, 0, 10) for _ in range(21)]
    child = span(wid, tr, 2, 1, 2, 3)
    items = [s.model_dump(mode="json") for s in [*samples, child]]
    post = base + "/telemetry/batches"
    assert (await c.post(post, headers=h, json={"events": items})).json()["accepted"] == 22
    q = {"environment_id": "application"}
    url = base + "/investigation/traces"
    first = (await c.get(url, headers=h, params=q)).json()
    assert len(first["items"]) == 20 and first["next_offset"] == 20
    second = (
        await c.get(url, headers=h, params={**q, "offset": 20, "until_us": first["end_us"]})
    ).json()
    assert len(second["items"]) == 2 and not set(r["trace_id"] for r in first["items"]) & set(
        r["trace_id"] for r in second["items"]
    )
    assert (await c.get(url + "/" + tr, headers=h, params=q)).json()["state"] == "partial"
    before_parent = (await c.get(base + "/investigation", headers=h, params=q)).json()
    assert before_parent["graph"]["edges"] == []
    parent = span(wid, tr, 1, None, 0, 20, "sentinel-web")
    parent.occurred_at = child.occurred_at - timedelta(milliseconds=2)
    assert (
        await c.post(post, headers=h, json={"events": [parent.model_dump(mode="json")]})
    ).status_code == 200
    result = (
        await c.get(
            url,
            headers=h,
            params={**q, "service_id": "sentinel-api", "min_ms": 15, "status": "error"},
        )
    ).json()
    assert result["items"] == [
        dict(
            trace_id=tr,
            start_us=round(parent.occurred_at.timestamp() * 1e6),
            duration_us=20000,
            spans=2,
            errors=1,
        )
    ]
    inf = (await c.get(base + "/investigation", headers=h, params=q)).json()
    assert inf["graph"]["edges"][0]["declared"] is False
    assert (await c.get(url + "/" + tr, headers=h, params=q)).json()["state"] == "timing estimate"
