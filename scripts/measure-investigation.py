"""Time the real one-worker M5 API and its bounded algorithms on a disposable SQLite file."""

import argparse
import json
import os
import runpy
import sqlite3
import subprocess
import sys
import time
from collections import defaultdict
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

import httpx

ROOT = Path(__file__).resolve().parents[1]
harness = runpy.run_path(str(ROOT / "scripts/measure-telemetry.py"))
sys.path.insert(0, str(ROOT / "backend"))


@contextmanager
def server(db):
    env = {
        **os.environ,
        "SENTINEL_PROFILE": "test",
        "DATABASE_URL": "sqlite:///" + db.as_posix(),
        "AUTH_ISSUER": "",
        "AUTH_AUDIENCE": "",
        "AUTH_PUBLISHABLE_KEY": "",
    }
    start = time.perf_counter()
    with subprocess.Popen(
        [sys.executable, str(ROOT / "scripts/measure-telemetry.py"), "worker"],
        cwd=ROOT,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as child:
        try:
            announced = child.stdout.readline()
            if not announced:
                raise RuntimeError(
                    "Benchmark worker exited before announcing readiness"
                )
            port, pid, token = json.loads(announced)
            with httpx.Client(
                base_url=f"http://127.0.0.1:{port}/api/v1",
                trust_env=False,
                timeout=10,
                headers={"Authorization": "Bearer " + token},
            ) as client:
                for _ in range(80):
                    try:
                        if client.get("/ready").is_success:
                            break
                    except httpx.ConnectError:
                        time.sleep(0.05)
                else:
                    raise RuntimeError("Benchmark worker did not become ready")
                yield client, pid, round(time.perf_counter() - start, 3)
        finally:
            if child.poll() is None:
                child.stdin.write("stop\n")
                child.stdin.flush()


def benchmark(folder):
    from app.db import create_db
    from app.investigation.correlation import correlate, rank
    from app.investigation.graph import reverse_paths
    from app.investigation.queries import Window, bounds, signals, topology
    from app.investigation.traces import analyze_trace
    from app.telemetry.models import Event

    samples = defaultdict(list)

    def timed(key, fn, *args):
        t = time.perf_counter_ns()
        result = fn(*args)
        samples[key].append((time.perf_counter_ns() - t) / 1e6)
        return result

    db = folder / "benchmark.db"
    starts = []
    for _ in range(2):
        with server(db) as (_, _, seconds):
            starts.append(seconds)
    with server(db) as (c, pid, seconds):
        starts.append(seconds)
        wid = (
            c.post("/workspaces", json={"name": "Investigation benchmark"})
            .raise_for_status()
            .json()["id"]
        )
        base = f"/workspaces/{wid}"

        def get(route):
            return c.get(base + route, params=q).raise_for_status().json()

        with closing(sqlite3.connect(db)) as conn:
            size = conn.execute("pragma page_size").fetchone()[0]
            original = conn.execute("pragma page_count").fetchone()[0]
        initial = harness["counters"](pid)
        run = (
            c.post(base + "/simulation-runs", json={"seed": 42})
            .raise_for_status()
            .json()
        )
        rid = run["id"]
        q = {"run_id": rid, "minutes": 15}
        for step in range(1, 13):
            if step == 5:
                cmd = {
                    "action": "fault",
                    "scenario": "database_pool_exhaustion",
                    "duration": 6,
                }
            else:
                time.sleep(5.05)
                cmd = {"action": "tick"}
            run = (
                c.post(
                    base + "/simulation-runs/" + rid,
                    json={**cmd, "version": run["version"]},
                )
                .raise_for_status()
                .json()
            )
            assert run["step"] == step
            investigation = timed("investigation_http", lambda: get("/investigation"))
            timed("impact_http", lambda: get("/investigation/impact/database"))
            traces = timed("search_http", lambda: get("/investigation/traces"))
            trace = traces["items"][0]["trace_id"]
            timed("trace_http", get, "/investigation/traces/" + trace)
            timed(
                "m4_timeline_http",
                lambda: c.get(
                    base + "/detection/timeline", params={**q, "service_id": "database"}
                ).raise_for_status(),
            )
        final = harness["counters"](pid)
        assert investigation["groups"]
        engine = create_db(db)
        with engine.connect() as connection:
            f = Window(run_id=UUID(rid))
            scope, args = bounds(connection, UUID(wid), f)
            frames, complete = signals(connection, UUID(wid), UUID(rid), args)
            hit_frame = max(frames.values(), key=len)
            with closing(sqlite3.connect(db)) as raw:
                pages = raw.execute("pragma page_count").fetchone()[0]
                count = raw.execute("select count(*) from telemetry_events").fetchone()[
                    0
                ]
                span_events = [
                    Event.model_validate_json(doc)
                    for (doc,) in raw.execute(
                        "select document from telemetry_events where type='span' and trace_id=?",
                        (trace,),
                    )
                ]
            for _ in range(30):
                graph = timed(
                    "graph_query_build", lambda: topology(connection, f, scope, args)
                )
                timed("reverse_bfs", reverse_paths, graph.edges, "database")
                timed("group_and_rank", correlate, frames, graph.edges, complete)
                timed("rank_one_interval", rank, hit_frame, graph.edges)
                timed(
                    "trace_processing",
                    lambda: analyze_trace(trace, span_events, [], []),
                )
        engine.dispose()
        return {
            "steps": 12,
            "rows": count,
            "spans_per_trace": len(span_events),
            "fresh_worker_to_ready_s": starts,
            "worker_cpu_s": round(final["CPU"] - initial["CPU"], 3),
            "worker_peak_mib": round(final["PeakWorkingSet64"] / 1048576, 2),
            "database_growth_bytes": (pages - original) * size,
            "timings": {k: harness["summary"](v) for k, v in samples.items()},
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    options = parser.parse_args()
    with TemporaryDirectory(prefix="sentinel-m5-bench-") as d:
        result = benchmark(Path(d))
    print(json.dumps(result, indent=2))
    if options.output:
        options.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
