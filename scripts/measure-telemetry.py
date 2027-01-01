"""Time a ten-minute commerce run plus bounded authenticated import bursts in a disposable DB."""

import argparse
import json
import math
import os
import sqlite3
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from uuid import uuid4

import httpx

ROOT = Path(__file__).resolve().parents[1]


def worker() -> None:
    import socket

    import uvicorn
    from alembic import command
    from alembic.config import Config

    sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "backend/tests")]
    from app.main import create_app
    from issuer_fixture import Issuer

    command.upgrade(Config("backend/alembic.ini"), "head")
    api = create_app()
    issuer = Issuer()
    api.state.provider = issuer.provider
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        server = uvicorn.Server(
            uvicorn.Config(api, access_log=False, proxy_headers=False)
        )
        # The disposable signed fixture is sent only through the parent process's private pipe.
        print(
            json.dumps(
                [
                    listener.getsockname()[1],
                    os.getpid(),
                    issuer.session()["access_token"],
                ]
            ),
            flush=True,
        )

        def finish() -> None:
            sys.stdin.readline()
            server.should_exit = True

        threading.Thread(target=finish, daemon=True).start()
        server.run(sockets=[listener])
    issuer.client.close()


def counters(pid: int) -> dict[str, float]:
    cmd = (
        f"Get-Process -Id {pid} | Select-Object CPU,PeakWorkingSet64,WorkingSet64 | "
        "ConvertTo-Json -Compress"
    )
    return json.loads(
        subprocess.check_output(["powershell.exe", "-NoProfile", "-Command", cmd])
    )


def summary(samples: list[float]) -> dict[str, float]:
    return {
        "n": len(samples),
        "median_ms": round(median(samples), 2),
        "p95_ms": round(sorted(samples)[math.ceil(0.95 * len(samples)) - 1], 2),
    }


def measure(child: subprocess.Popen[str], db: Path, steps: int, import_bursts: bool) -> None:
    assert child.stdout
    port, worker_pid, token = json.loads(child.stdout.readline())
    with httpx.Client(
        base_url=f"http://127.0.0.1:{port}/api/v1",
        timeout=5,
        # Retire idle connections before the worker's five-second keep-alive
        # boundary. Never resend a simulation command after an ambiguous close.
        limits=httpx.Limits(keepalive_expiry=2),
        trust_env=False,
        headers={"Authorization": "Bearer " + token},
    ) as client:
        for _ in range(100):
            try:
                if client.get("/ready").is_success:
                    break
            except httpx.ConnectError:
                time.sleep(0.05)
        wid = (
            client.post("/workspaces", json={"name": "Benchmark"})
            .raise_for_status()
            .json()["id"]
        )
        path = f"/workspaces/{wid}"

        def batches(size: int, concurrency: int) -> dict[str, object]:
            def send(_: int) -> float:
                body = {
                    "events": [
                        {
                            "workspace_id": wid,
                            "environment_id": "application",
                            "event_id": str(uuid4()),
                            "service_id": "sentinel-api",
                            "occurred_at": datetime.now(UTC).isoformat(),
                            "payload": {
                                "type": "log",
                                "message": "Benchmark observation",
                            },
                        }
                        for _ in range(size)
                    ]
                }
                begin = time.perf_counter()
                result = (
                    client.post(path + "/telemetry/batches", json=body)
                    .raise_for_status()
                    .json()
                )
                assert result["accepted"] == size
                return (time.perf_counter() - begin) * 1000

            start = time.perf_counter()
            with ThreadPoolExecutor(concurrency) as pool:
                durations = list(pool.map(send, range(6)))
            return {
                **summary(durations),
                "batch": size,
                "clients": concurrency,
                "events_per_second": round(6 * size / (time.perf_counter() - start), 1),
            }

        # On Windows the venv redirector can have a different PID from the serving interpreter.
        initial = counters(worker_pid)
        bursts = (
            [batches(size, clients) for size in (10, 100) for clients in (1, 4)]
            if import_bursts else []
        )
        run_workspace = client.post("/workspaces", json={"name": "Commerce benchmark"})
        path = "/workspaces/" + run_workspace.raise_for_status().json()["id"]
        with closing(sqlite3.connect(db)) as conn:
            original = conn.execute("PRAGMA page_count").fetchone()[0]
        run = (
            client.post(path + "/simulation-runs", json={"seed": 42})
            .raise_for_status()
            .json()
        )
        durations = []
        reads = []
        timelines = []
        start = time.perf_counter()
        for step in range(1, steps + 1):
            time.sleep(max(0, start + 5 * step - time.perf_counter()))
            action = "fault" if step in (5, 45, 85) else "tick"
            body = {"action": action, "version": run["version"]}
            if action == "fault":
                body["scenario"] = "database_pool_exhaustion"
            begin = time.perf_counter()
            run = (
                client.post(path + "/simulation-runs/" + run["id"], json=body)
                .raise_for_status()
                .json()
            )
            durations.append((time.perf_counter() - begin) * 1000)
            begin = time.perf_counter()
            client.get(path + "/overview").raise_for_status()
            reads.append((time.perf_counter() - begin) * 1000)
            begin = time.perf_counter()
            timeline = client.get(path + "/detection/timeline", params={
                "service_id": "database", "run_id": run["id"]
            }).raise_for_status().json()
            assert timeline["items"][0]["status"] == "scored"
            timelines.append((time.perf_counter() - begin) * 1000)
        final = counters(worker_pid)
        elapsed = time.perf_counter() - start
        with closing(sqlite3.connect(db)) as conn:
            pages = conn.execute("PRAGMA page_count").fetchone()[0]
            size = conn.execute("PRAGMA page_size").fetchone()[0]
            count = conn.execute(
                "SELECT COUNT(*) FROM telemetry_events WHERE environment_id='commerce'"
            ).fetchone()[0]
        print(
            json.dumps(
                {
                    "bursts": bursts,
                    "steps": run["step"],
                    "state": run["state"],
                    "commerce_rows": count,
                    "seconds": round(elapsed, 1),
                    "step_request": summary(durations),
                    "overview": summary(reads),
                    "detection_timeline": summary(timelines),
                    "sqlite_growth_bytes": (pages - original) * size,
                    "worker_cpu_seconds_including_bursts": final["CPU"]
                    - initial["CPU"],
                    "peak_working_set_mib": round(
                        final["PeakWorkingSet64"] / 1048576, 1
                    ),
                },
                indent=2,
            )
        )


if __name__ == "__main__":
    if sys.argv[1:] == ["worker"]:
        worker()
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument(
            "--steps",
            type=int,
            default=120,
            help="Five-second simulation advances, from 1 to 120",
        )
        parser.add_argument("--no-import-bursts", action="store_true",
                            help="Measure the isolated simulator and detector without import clients.")
        options = parser.parse_args()
        steps = options.steps
        if not 1 <= steps <= 120:
            parser.error("--steps must be between 1 and 120")
        with TemporaryDirectory(prefix="sentinel-m3-benchmark-") as folder:
            db = Path(folder) / "benchmark.db"
            env = {
                **os.environ,
                "SENTINEL_PROFILE": "test",
                "DATABASE_URL": "sqlite:///" + db.as_posix(),
                "AUTH_ISSUER": "",
                "AUTH_AUDIENCE": "",
                "AUTH_PUBLISHABLE_KEY": "",
            }
            with subprocess.Popen(
                [sys.executable, __file__, "worker"],
                cwd=ROOT,
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
            ) as child:
                try:
                    measure(child, db, steps, not options.no_import_bursts)
                finally:
                    assert child.stdin
                    child.stdin.write("stop\n")
                    child.stdin.flush()
