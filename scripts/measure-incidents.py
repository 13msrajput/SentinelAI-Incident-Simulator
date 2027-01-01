"""Measure a disposable native M6 serving worker with the established Windows harness."""

import json
import runpy
import sqlite3
from collections import defaultdict
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
harness = runpy.run_path(str(ROOT / "scripts/measure-investigation.py"))
server = harness["server"]
counter = harness["harness"]["counters"]
summary = harness["harness"]["summary"]


def measure(folder: Path) -> dict[str, object]:
    path = folder / "benchmark.db"
    timings = defaultdict(list)
    starts = []

    def bytes_used():
        with closing(sqlite3.connect(path)) as db:
            return (
                db.execute("pragma page_count").fetchone()[0]
                * db.execute("pragma page_size").fetchone()[0]
            )

    for _ in range(2):
        with server(path) as (_, _, seconds):
            starts.append(seconds)
    with server(path) as (c, pid, seconds):
        starts.append(seconds)
        wid = (
            c.post("/workspaces", json={"name": "Disposable response benchmark"})
            .raise_for_status()
            .json()["id"]
        )
        base = "/workspaces/" + wid
        incidents = base + "/environments/commerce/incidents"

        def request(key, method, route, body=None):
            start = perf_counter_ns()
            result = c.request(method, route, json=body).raise_for_status().json()
            timings[key].append((perf_counter_ns() - start) / 1e6)
            return result

        initial = counter(pid)
        size = bytes_used()
        run = (
            c.post(base + "/simulation-runs", json={"seed": 42})
            .raise_for_status()
            .json()
        )
        request(
            "fault_interval_and_promotion",
            "POST",
            base + "/simulation-runs/" + run["id"],
            {
                "action": "fault",
                "scenario": "database_pool_exhaustion",
                "version": run["version"],
            },
        )
        i = c.get(incidents).raise_for_status().json()["items"][0]
        detail = incidents + "/" + i["id"]
        revision = i["revision"]
        for n in range(10):
            request(
                "manual_creation",
                "POST",
                incidents,
                {
                    "request_key": str(uuid4()),
                    "title": "Follow-up observation " + str(n),
                    "description": "New latency observation",
                    "severity": "medium",
                    "service": "checkout",
                },
            )
            request("queue", "GET", incidents)
            request("detail", "GET", detail)
            request("timeline", "GET", detail + "/timeline")
            request("analytics", "GET", incidents + "/analytics")
            revision = request(
                "capture",
                "POST",
                detail + "/commands",
                {"revision": revision, "change": {"kind": "snapshot"}},
            )["incident"]["revision"]
        final = counter(pid)
        return {
            "fresh_worker_to_ready_s": starts,
            "worker_peak_mib": round(final["PeakWorkingSet64"] / 1048576, 2),
            "worker_cpu_seconds": round(final["CPU"] - initial["CPU"], 3),
            "database_growth_bytes": bytes_used() - size,
            "timings": {k: summary(v) for k, v in timings.items()},
        }


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        print(json.dumps(measure(Path(directory)), indent=2))
