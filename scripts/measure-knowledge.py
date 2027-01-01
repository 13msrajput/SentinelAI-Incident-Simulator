"""Measure one native serving worker against a disposable database."""

import json
import runpy
import sqlite3
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
harness = runpy.run_path(str(ROOT / "scripts/measure-investigation.py"))


def measure(folder):
    db = folder / "knowledge.db"
    samples = defaultdict(list)
    with harness["server"](db) as (c, pid, startup):

        def timed(label, method, path, **kwargs):
            start = perf_counter()
            response = c.request(method, path, **kwargs)
            samples[label].append((perf_counter() - start) * 1000)
            return response.raise_for_status().json()

        wid = (
            c.post("/workspaces", json={"name": "Disposable measurement"})
            .raise_for_status()
            .json()["id"]
        )
        base = "/workspaces/" + wid
        library = base + "/runbooks"
        books = c.get(library).raise_for_status().json()
        for b in books[:8]:
            doc = (
                c.get(library + "/" + b["id"] + "/1")
                .raise_for_status()
                .json()["document"]
            )
            timed(
                "ingest_index_and_commit",
                "POST",
                library,
                json={"id": str(uuid4()), "previous": 0, "document": doc},
            )
        for _ in range(16):
            timed(
                "scoped_search",
                "POST",
                library + "/search",
                json={
                    "query": "connection acquisition pool timeout",
                    "service": "database",
                    "k": 3,
                },
            )
        run = (
            c.post(base + "/simulation-runs", json={"seed": 42})
            .raise_for_status()
            .json()
        )
        c.post(
            base + "/simulation-runs/" + run["id"],
            json={
                "version": run["version"],
                "action": "fault",
                "scenario": "database_pool_exhaustion",
            },
        ).raise_for_status()
        incidents = base + "/environments/commerce/incidents"
        i = c.get(incidents).raise_for_status().json()["items"][0]
        path = incidents + "/" + i["id"] + "/investigations"
        for _ in range(4):
            key = str(uuid4())
            timed(
                "collect_rank_prepare",
                "POST",
                path,
                json={"id": key, "revision": i["revision"]},
            )
            report = timed("finalize", "POST", path + "/" + key + "/finish")["report"]
            for label, ms in report["duration_ms"].items():
                samples[label].append(ms)

        def start_job(key):
            return c.post(path, json={"id": key, "revision": i["revision"]})

        with ThreadPoolExecutor(2) as workers:
            race = list(workers.map(start_job, [str(uuid4()), str(uuid4())]))
        winner = next(r for r in race if r.is_success)
        timed("cancel", "POST", path + "/" + winner.json()["id"] + "/cancel")
        counters = harness["harness"]["counters"](pid)
        with closing(sqlite3.connect(db)) as conn:
            index_bytes = conn.execute(
                "SELECT sum(length(CAST(passages AS BLOB))) FROM runbook_versions"
            ).fetchone()[0]
        return {
            "startup_s": startup,
            "worker_peak_mib": round(counters["PeakWorkingSet64"] / 1048576, 2),
            "worker_working_set_mib": round(counters["WorkingSet64"] / 1048576, 2),
            "private_index_bytes": index_bytes,
            "private_documents": 8,
            "templates": len(books),
            "race_statuses": sorted(r.status_code for r in race),
            "report_bytes": len(json.dumps(report).encode()),
            "model_bytes_downloaded": 0,
            "timings": {
                k: harness["harness"]["summary"](v) for k, v in samples.items()
            },
        }


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        print(json.dumps(measure(Path(directory)), indent=2))
