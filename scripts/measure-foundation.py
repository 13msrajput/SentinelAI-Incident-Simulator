"""Measure three fresh local API processes against the migrated native database."""

import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]


def worker() -> None:
    import socket
    import threading

    import uvicorn

    # Reserve the actual listener throughout startup. No other local service is touched.
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        server = uvicorn.Server(
            uvicorn.Config("app.main:app", access_log=False, proxy_headers=False)
        )
        sys.path.insert(0, str(ROOT / "backend"))
        print(listener.getsockname()[1], flush=True)

        def stop_on_input() -> None:
            sys.stdin.readline()
            server.should_exit = True

        threading.Thread(target=stop_on_input, daemon=True).start()
        server.run(sockets=[listener])


def sample() -> tuple[float, list[float]]:
    start = time.perf_counter()
    with subprocess.Popen(
        [sys.executable, __file__, "worker"],
        cwd=ROOT,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    ) as child:
        assert child.stdout and child.stdin
        try:
            port = int(child.stdout.readline())
            url = f"http://127.0.0.1:{port}/api/v1/ready"
            while True:
                try:
                    with urllib.request.urlopen(url, timeout=1) as response:
                        if json.load(response)["status"] != "ok":
                            raise RuntimeError("Readiness failed.")
                    break
                except OSError:
                    if child.poll() is not None or time.perf_counter() - start > 15:
                        raise RuntimeError("API did not become ready.") from None
                    time.sleep(0.02)
            startup = (time.perf_counter() - start) * 1000
            durations = []
            for _ in range(20):
                begin = time.perf_counter()
                with urllib.request.urlopen(url, timeout=2) as response:
                    assert json.load(response)["status"] == "ok"
                durations.append((time.perf_counter() - begin) * 1000)
            return startup, durations
        finally:
            if child.poll() is None:
                child.stdin.write("stop\n")
                child.stdin.flush()


if __name__ == "__main__":
    if sys.argv[1:] == ["worker"]:
        worker()
    else:
        os.chdir(ROOT)
        starts, probes = zip(*(sample() for _ in range(3)), strict=True)
        timings = sorted(t for run in probes for t in run)
        print(
            json.dumps(
                {
                    "fresh_process_ms": [round(t, 1) for t in starts],
                    "warm_requests": len(timings),
                    "warm_median_ms": round(statistics.median(timings), 2),
                    "warm_p95_ms": round(timings[56], 2),
                }
            )
        )
