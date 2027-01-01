"""Synthetic samples on scripts/rehearse.py's disposable database only."""

import math
import time
from concurrent.futures import ThreadPoolExecutor
from statistics import median
from threading import Barrier
from uuid import UUID, uuid4

import httpx


def summarize(times):
    return {
        "n": len(times),
        "median_ms": round(median(times), 2),
        "p95_ms": round(sorted(times)[math.ceil(len(times) * 0.95) - 1], 2),
        "max_ms": round(max(times), 2),
    }


def measure(lab):
    c = lab.client
    samples = {}
    errors = []

    def timed(key, method, path, **kwargs):
        start = time.perf_counter()
        try:
            response = c.request(method, path, **kwargs)
        except httpx.TransportError as exc:
            errors.append([key, type(exc).__name__])
            print("Transport failure", errors[-1], flush=True)
            return None
        elapsed = 1000 * (time.perf_counter() - start)
        if not response.is_success:
            errors.append([key, response.status_code])
            if key in ("solo", "mixed"):
                print("Failed read", path.rsplit("/", 1)[-1], flush=True)
            print(
                "HTTP failure",
                key,
                response.status_code,
                round(elapsed, 2),
                "ms",
                flush=True,
            )
            return None
        samples.setdefault(key, []).append(elapsed)
        return response.json()

    def start_run(config):
        session = c.post("/demo-sessions").raise_for_status().json()
        c.headers["Authorization"] = "Bearer " + session["token"]
        base = "/workspaces/" + session["workspace_id"]
        run = c.post(base + "/simulation-runs", json=config).raise_for_status().json()
        return base, run, base + "/simulation-runs/" + run["id"]

    shortfall = False
    if lab.mode in {"load", "paired", "fixed", "soak"}:
        base, run, path = start_run({"seed": 42})
        started = time.perf_counter()
        acknowledged = started
        skipped = []
        for step in range(1, 121):
            # Monitor.tsx rearms after a response. Keep the legacy open-loop
            # schedule separately to expose cadence guard returns under jitter.
            target = (
                acknowledged + 5.5
                if lab.mode in {"paired", "soak"}
                else started + 5 * step
            )
            time.sleep(max(0, target - time.perf_counter()))
            sent = time.perf_counter()
            previous = run["step"]
            cmd = {"action": "tick", "version": run["version"]}
            if step in (5, 45, 85):
                cmd.update(action="fault", scenario="database_pool_exhaustion")
            run = timed("advance", "POST", path, json=cmd)
            if not run:
                break
            if run["step"] == previous:
                skipped.append([step, round(sent - acknowledged, 3)])
            acknowledged = time.perf_counter()
            timed("overview", "GET", base + "/overview")
            result = timed(
                "timeline",
                "GET",
                base + "/detection/timeline",
                params={"service_id": "database", "run_id": run["id"]},
            )
            if result:
                assert result["items"][0]["status"] == "scored"
            if step % 20 == 0:
                print(
                    "Interval",
                    step,
                    "accepted step",
                    run["step"],
                    "errors",
                    len(errors),
                    flush=True,
                )
        print("Soak", round(time.perf_counter() - started, 1), "seconds", flush=True)
        print(
            "Unchanged ticks and seconds since prior acknowledgement",
            skipped,
            flush=True,
        )
        shortfall = not run or run["step"] != 120 or run["state"] != "stopped"
        if shortfall:
            print("Soak did not reach 120 accepted steps", flush=True)
        lab.resources(UUID(base.split("/")[-1]))
        print(
            "Soak stats",
            {key: summarize(row) for key, row in samples.items()},
            errors,
            flush=True,
        )
    if lab.mode in {"fixed", "soak"}:
        assert not errors and not shortfall
        return
    # Twelve five-second observations precede the read burst.
    base, run, path = start_run({"seed": 42})
    for step in range(1, 13):
        time.sleep(5)
        cmd = {"action": "tick", "version": run["version"]}
        if step == 10:
            cmd.update(action="fault", scenario="database_pool_exhaustion")
        run = c.post(path, json=cmd).raise_for_status().json()
        assert run["step"] == step
    cases = base + "/environments/commerce/incidents"
    case = c.get(cases).raise_for_status().json()["items"][0]
    jobs = cases + "/" + case["id"] + "/investigations"
    job = str(uuid4())
    start = time.perf_counter()
    c.post(jobs, json={"id": job, "revision": case["revision"]}).raise_for_status()
    report = c.post(jobs + "/" + job + "/finish").raise_for_status().json()
    assert report["state"] == "complete" and report["report"]["mode"] == "deterministic"
    print(
        "Investigation ms", round((time.perf_counter() - start) * 1000, 2), flush=True
    )

    def wave(index):
        route = ["/overview", "/investigation", "/logs", "/investigation"][index]
        barrier.wait(timeout=10)
        timed(
            "mixed" if width == 4 else "solo",
            "GET",
            base + route,
            params={"minutes": 1, "run_id": run["id"]},
        )

    with ThreadPoolExecutor(4) as pool:
        for width in (1, 4):
            barrier = Barrier(width)
            for _ in range(12):
                list(pool.map(wave, range(width)))
    print(
        "Read stats",
        {key: summarize(row) for key, row in samples.items()},
        errors,
        flush=True,
    )
    if lab.mode == "reads":
        assert not errors, "Standalone read failure"
        return
    base, run, path = start_run({"pattern": "burst"})
    for index in range(32):
        time.sleep(5)
        run = (
            c.post(path, json={"action": "tick", "version": run["version"]})
            .raise_for_status()
            .json()
        )
        page = timed(
            "prediction",
            "GET",
            base + "/predictions",
            params={"service_id": "gateway", "run_id": run["id"]},
        )
        if index >= 12:
            ledger = c.get(base + "/models").raise_for_status().json()["ledger"]
            assert all(release["verified"] for release in ledger["releases"])
    assert page and page["status"] == "scored"
    print(
        "Prediction", summarize(samples["prediction"]), "failures", errors, flush=True
    )
    assert not errors and not shortfall, "Constrained rehearsal did not meet all checks"
