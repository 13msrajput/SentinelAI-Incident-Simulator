"""Local Windows benchmark. Start an isolated worker with the existing signed fixture."""

import json
import runpy
import sqlite3
from collections import defaultdict
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

ROOT = Path(__file__).resolve().parents[1]
harness = runpy.run_path(str(ROOT / "scripts/measure-investigation.py"))


def measure(folder):
    path = folder / "outlook.db"
    samples = defaultdict(list)
    with (
        harness["server"](path) as (client, pid, startup),
        closing(sqlite3.connect(path)) as db,
    ):

        def timed(key, method, route, **kwargs):
            start = perf_counter_ns()
            response = client.request(method, route, **kwargs).raise_for_status()
            samples[key].append((perf_counter_ns() - start) / 1e6)
            return response.json()

        def size():
            return (
                db.execute("PRAGMA page_count").fetchone()[0]
                * db.execute("PRAGMA page_size").fetchone()[0]
            )

        wid = (
            client.post("/workspaces", json={"name": "Disposable evaluation"})
            .raise_for_status()
            .json()["id"]
        )
        base = "/workspaces/" + wid
        before = size()
        run = (
            client.post(base + "/simulation-runs", json={"pattern": "burst"})
            .raise_for_status()
            .json()
        )
        params = {"service_id": "gateway", "run_id": run["id"]}
        for i in range(32):
            # Advance only the disposable fixture's wall-clock throttle, never the model inputs.
            with db:
                db.execute(
                    "UPDATE simulation_runs SET last_tick=0 WHERE workspace_id=?",
                    (wid,),
                )
            run = timed(
                "advance",
                "POST",
                base + "/simulation-runs/" + run["id"],
                json={"action": "tick", "version": run["version"]},
            )
            assert run["step"] == i + 1
            page = timed("predictions", "GET", base + "/predictions", params=params)
            if i >= 12:
                registry = timed("registry", "GET", base + "/models")
                assert registry["ledger"]["releases"][0]["verified"]
        assert page["status"] == "scored" and page["shifts"][0]["count"] == 33
        rows = db.execute(
            "SELECT at,document FROM prediction_points ORDER BY at,service_id"
        ).fetchall()
        grouped = defaultdict(float)
        for at, raw in rows:
            record = json.loads(raw)
            if record["status"] == "scored":
                samples["single_inference"].append(record["elapsed_us"] / 1000)
                grouped[at] += record["elapsed_us"] / 1000
        samples["eleven_inferences_summed"] = list(grouped.values())
        counters = harness["harness"]["counters"](pid)
        result = {
            "startup_s": startup,
            "worker_peak_mib": counters["PeakWorkingSet64"] / 1048576,
            "resident_mib": counters["WorkingSet64"] / 1048576,
            "db_growth": size() - before,
            "rows": len(rows),
            "prediction_json_bytes": sum(len(raw.encode()) for _, raw in rows),
        }
    from app.prediction.core import METRICS, forecast
    from app.prediction.registry import DEFAULT, load

    bundle = load(DEFAULT)
    assert bundle
    # Isolate the forecast arithmetic from network, artifact loading, SQL and classification.
    from app.prediction.core import project

    windows = defaultdict(list)
    vectors = []
    for at, raw in rows:
        point = json.loads(raw)
        windows[at].append(tuple(point["observed"]))
    batches = list(windows.items())
    for i in range(11):
        x = project([(at, values[i]) for at, values in batches[-6:]], batches[-1][0])
        assert x
        vectors.append(x)
    for _ in range(500):
        start = perf_counter_ns()
        batch = [
            forecast(x, k, choices[k], int(h))
            for x in vectors
            for h, choices in bundle.methods.items()
            for k in METRICS[: 5 + int(x[-1])]
        ]
        samples["forecast_112_values"].append((perf_counter_ns() - start) / 1e6)
        assert len(batch) == 112
    return result | {
        "latency_ms": {
            key: {
                "n": len(v),
                "p50": sorted(v)[(len(v) - 1) // 2],
                "p95": sorted(v)[(95 * len(v) - 1) // 100],
                "maximum": max(v),
            }
            for key, v in samples.items()
        }
    }


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        print(json.dumps(measure(Path(directory)), indent=2))
