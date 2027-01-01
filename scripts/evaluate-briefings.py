"""Independently resolve report citations against disposable source records."""

import json
import runpy
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
harness = runpy.run_path(str(ROOT / "scripts/measure-investigation.py"))


def setup_case(c, fault):
    wid = (
        c.post("/workspaces", json={"name": "Evaluation workspace"})
        .raise_for_status()
        .json()["id"]
    )
    base = "/workspaces/" + wid
    queue = base + "/environments/commerce/incidents"
    if fault:
        run = (
            c.post(base + "/simulation-runs", json={"seed": 42})
            .raise_for_status()
            .json()
        )
        c.post(
            base + "/simulation-runs/" + run["id"],
            json={"action": "fault", "scenario": fault, "version": run["version"]},
        ).raise_for_status()
        i = c.get(queue).raise_for_status().json()["items"][0]
    else:
        i = (
            c.post(
                queue,
                json={
                    "request_key": str(uuid4()),
                    "service": "checkout",
                    "title": "Checkout observation",
                    "description": "Delayed calls reported by operator",
                    "severity": "medium",
                },
            )
            .raise_for_status()
            .json()
        )
    path = queue + "/" + i["id"]
    d = c.get(path).raise_for_status().json()
    if fault == "database_pool_exhaustion":
        d = (
            c.post(
                path + "/commands",
                json={
                    "revision": i["revision"],
                    "change": {
                        "kind": "assessment",
                        "decision": "rejected",
                        "snapshot": d["snapshot_revision"],
                        "service": "database",
                        "reason": "Need corroborating observations",
                    },
                },
            )
            .raise_for_status()
            .json()
        )
    return base, path, d


def check_claims(c, raw, base, d, report):
    wid = base.rsplit("/", 1)[-1]
    snap = d["latest_snapshot"]
    counts = Counter()
    for claim in report["claims"]:
        ref = claim["citation"]
        src = report["sources"][ref]
        fields = src["fields"]
        counts["citation_resolved"] += 1
        kind = claim["section"]
        if ref.startswith("book/"):
            document = (
                c.get(base + f"/runbooks/{fields['document']}/{fields['version']}")
                .raise_for_status()
                .json()["document"]
            )
            assert (
                document["body"][fields["start"] : fields["end"]] == fields["excerpt"]
            )
            assert (
                kind == "Recommended diagnostic steps"
                or document["title"] in claim["text"]
            )
        elif ref.startswith("event/"):
            doc = json.loads(
                raw.execute(
                    "SELECT document FROM telemetry_events WHERE workspace_id=? AND environment_id=? AND event_id=?",
                    (wid, "commerce", ref.split("/")[1]),
                ).fetchone()[0]
            )
            assert (
                doc["payload"] == fields["payload"]
                and doc["service_id"] in claim["text"]
            )
            payload = doc["payload"]
            if payload["type"] == "span":
                assert f"{payload['duration_ms']:g} ms" in claim["text"]
            if payload["type"] == "metric":
                assert f"{payload['value']:g} {payload['unit']}" in claim["text"]
            if payload["type"] == "log":
                assert payload["message"] in claim["text"]
        elif kind == "Executive summary":
            assert all(
                str(d["incident"][k]) in claim["text"]
                for k in ("severity", "status", "reference", "revision")
            )
        elif kind == "Recovery assessment":
            assert (
                snap["recovery"] == fields["recovery"]
                and snap["recovery"] in claim["text"]
            )
        elif kind == "Ranked hypotheses":
            expected = snap["group"]["candidates"][fields["position"] - 1]
            assert (
                expected["service"] in claim["text"]
                and f"{expected['score']:g}" in claim["text"]
            )
        elif kind == "Observed symptoms":
            signal = next(
                x["signal"]
                for x in snap["group"]["candidates"]
                if x["signal"]["event_id"] == fields["event_id"]
            )
            assert (
                f"{signal['latency_ms']:g} ms" in claim["text"]
                and f"{signal['error_pct']:g}%" in claim["text"]
            )
        elif kind == "Dependency and potential impact":
            assert fields["paths"] in [x["paths"] for x in snap["group"]["candidates"]]
            assert all(service in claim["text"] for service in fields["paths"])
        elif kind == "Operator history":
            payload = json.loads(
                raw.execute(
                    "SELECT payload FROM incident_events WHERE workspace_id=? AND incident_id=? AND revision=?",
                    (wid, d["incident"]["id"], int(ref.split("/")[1])),
                ).fetchone()[0]
            )
            assert payload["decision"] in claim["text"]
        else:
            raise AssertionError("Unreviewed claim type")
        counts["source_support_checks_passed"] += 1
    return counts


def evaluate(folder):
    db = folder / "briefings.db"
    rows = []
    with harness["server"](db) as (c, _, _), closing(sqlite3.connect(db)) as raw:
        for fault in [
            None,
            "database_pool_exhaustion",
            "api_timeout",
            "payment_failure",
        ]:
            base, path, d = setup_case(c, fault)
            job = str(uuid4())
            c.post(
                path + "/investigations",
                json={"id": job, "revision": d["incident"]["revision"]},
            ).raise_for_status()
            report = (
                c.post(path + "/investigations/" + job + "/finish")
                .raise_for_status()
                .json()["report"]
            )
            counts = check_claims(c, raw, base, d, report)
            assert report["mode"] == "deterministic"
            if not fault:
                assert any("No correlated snapshot" in gap for gap in report["gaps"])
            if fault == "database_pool_exhaustion":
                assert any("disputed" in gap for gap in report["gaps"])
            rows.append(
                dict(
                    case=fault or "manual_without_snapshot",
                    claims=len(report["claims"]),
                    **counts,
                    sections=sorted({x["section"] for x in report["claims"]}),
                    gaps=len(report["gaps"]),
                )
            )
    return rows


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        print(json.dumps(evaluate(Path(directory)), indent=2))
