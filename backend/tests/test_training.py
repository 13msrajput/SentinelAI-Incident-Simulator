from dataclasses import replace
from uuid import uuid4

import numpy as np
import pytest
from sklearn.ensemble import IsolationForest

from app.detection.artifact import active, path_adjustment
from training.corpus import Sample
from training.evaluation import calibrate, episodes, metrics
from training.experiment import encode_forest

pytest_plugins = ["test_identity"]


def test_modified_metrics_and_matching_sidecar_cannot_claim_reviewed_dataset(tmp_path):
    import hashlib
    import json

    from app.detection.artifact import PIN
    from training.diagnostics import analyze

    digests = {}
    for name in ("metrics.jsonl", "truth.jsonl"):
        content = b"[]\n"
        (tmp_path / name).write_bytes(content)
        digests[name] = hashlib.sha256(content).hexdigest()
    claimed = json.loads(PIN.read_bytes())["dataset_sha256"]
    (tmp_path / "manifest.json").write_text(
        json.dumps({"checksums": digests, "dataset_sha256": claimed})
    )
    with pytest.raises(ValueError, match="reviewed release"):
        analyze(tmp_path)


def test_fitted_forest_export_and_validation_cut_point():
    rng = np.random.default_rng(982)
    normal = rng.normal(size=(150, 5)).astype(np.float32)
    forest = IsolationForest(n_estimators=8, max_samples=32, random_state=3, n_jobs=1).fit(normal)
    reviewed = active()
    assert reviewed is not None
    portable = reviewed.model_copy(
        update={"trees": encode_forest(forest), "normalizer": path_adjustment(32)}
    )
    unseen = np.vstack([normal[:10], normal[10:20] + 4])
    assert [portable.forest_score(tuple(x)) for x in unseen] == pytest.approx(
        -forest.score_samples(unseen), abs=1e-12
    )
    rows = [Sample(1, "gateway", 5 * i, (1.0,) * 5, i >= 3, ()) for i in range(6)]
    scores = np.array([0.1, 0.2, 0.3, 0.6, 0.7, np.nan])
    cut = calibrate(rows, scores)
    assert cut == 0.6
    assert metrics(rows, scores, cut)["fn"] == 1
    assert episodes(rows, scores, cut)["matched"] == 1
    late = [replace(r, at=r.at + 20) for r in rows]
    assert episodes(late, scores, cut)["delay_median_s"] == 0


@pytest.mark.anyio
async def test_private_feedback_and_retained_runs(system):
    from test_identity import auth

    c, issuer, _ = system
    headers = auth(issuer.session())
    wid = (
        await c.post("/api/v1/workspaces", headers=headers, json={"name": "Detection review"})
    ).json()["id"]
    base = "/api/v1/workspaces/" + wid
    run = (await c.post(base + "/simulation-runs", headers=headers, json={})).json()
    control = base + "/simulation-runs/" + run["id"]
    fault = (
        await c.post(
            control,
            headers=headers,
            json={"action": "fault", "version": 1, "scenario": "database_pool_exhaustion"},
        )
    ).json()
    scope = {"service_id": "database", "run_id": run["id"]}
    timeline = base + "/detection/timeline"
    before = (await c.get(timeline, headers=headers, params=scope)).json()
    opened = before["groups"][0]["opened"]
    review = f"{base}/detection/runs/{run['id']}/groups/{opened}/feedback"
    response = await c.post(review, headers=headers, json={"verdict": "false_alarm"})
    assert response.status_code == 200
    audit = (await c.get(base + "/audit-events", headers=headers)).json()
    assert response.headers["x-request-id"] in {e["request_id"] for e in audit}
    assert (
        await c.post(
            control, headers=headers, json={"action": "reset", "version": fault["version"]}
        )
    ).status_code == 200
    assert (await c.get(timeline, headers=headers, params=scope)).json()["groups"][0][
        "feedback"
    ] == "false_alarm"
    meta = (await c.get(base + "/detection/model", headers=headers)).json()
    assert len(meta["runs"]) == 2
    page = (await c.get(timeline, headers=headers, params=scope | {"before": opened})).json()
    assert all(p["at"] < opened for p in page["items"])
    assert (
        await c.get(timeline, headers=headers, params=scope | {"run_id": str(uuid4())})
    ).status_code == 404
