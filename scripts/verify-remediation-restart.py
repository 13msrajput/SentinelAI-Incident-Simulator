"""Replay the exact guest release across two real, disposable worker processes."""

import json
import runpy
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter, sleep
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
server = runpy.run_path(str(ROOT / "scripts/measure-investigation.py"))["server"]


def command(record, operation):
    return {
        "operation": operation,
        "digest": record["digest"],
        "revision": record["revision"],
        "request_key": str(uuid4()),
        "reason": "Reviewed the pool and caller observations",
    }


def check(path):
    with server(path) as (c, first, _):
        guest = c.post("/demo-sessions").raise_for_status().json()
        headers = {"Authorization": "Bearer " + guest["token"]}
        c.headers.update(headers)
        base = "/workspaces/" + guest["workspace_id"]
        run = (
            c.post(base + "/simulation-runs", json={"seed": 42})
            .raise_for_status()
            .json()
        )
        sim = base + "/simulation-runs/" + run["id"]
        c.post(
            sim,
            json={
                "action": "fault",
                "scenario": "database_pool_exhaustion",
                "version": 1,
            },
        ).raise_for_status()
        queue = base + "/environments/commerce/incidents"
        incident = c.get(queue).raise_for_status().json()["items"][0]
        route = queue + "/" + incident["id"] + "/remediations"
        view = c.get(route).raise_for_status().json()
        rec = (
            c.post(
                route,
                json={
                    "action": "commerce.restore",
                    "request_key": str(uuid4()),
                    "digest": view["digest"],
                },
            )
            .raise_for_status()
            .json()
        )
        target = route + "/" + rec["id"]
        approved = (
            c.post(target, json=command(rec, "approve")).raise_for_status().json()
        )
        release = command(approved, "release")
        start = perf_counter()
        saved = c.post(target, json=release).raise_for_status().json()
        assert saved["state"] == "verifying"
    with server(path) as (c, second, startup):
        c.headers.update(headers)
        assert first != second
        assert c.post(target, json=release).raise_for_status().json() == saved
        current = c.get(route).raise_for_status().json()
        assert current["run_version"] == 3 and current["verification"]["count"] == 1
        for version in (3, 4):
            sleep(5.5)
            run = (
                c.post(sim, json={"action": "tick", "version": version})
                .raise_for_status()
                .json()
            )
            assert run["version"] == version + 1
        result = c.post(target, json=command(saved, "verify")).raise_for_status().json()
        assert result["state"] == "succeeded"
        assert c.post(target, json=release).raise_for_status().json() == result
        elapsed = perf_counter() - start
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        states = dict(
            db.execute("SELECT state,count(*) FROM remediation_events GROUP BY state")
        )
        assert states == dict.fromkeys(
            [
                "proposed",
                "awaiting_approval",
                "approved",
                "executing",
                "verifying",
                "succeeded",
            ],
            1,
        )
        assert db.execute("SELECT version,step FROM simulation_runs").fetchall() == [
            (5, 4)
        ]
        assert db.execute("SELECT end_step FROM simulation_faults").fetchall() == [(2,)]
        assert db.execute("SELECT status FROM incidents").fetchall() == [("detected",)]
    return {
        "new_worker": True,
        "restart_startup_s": startup,
        "release_to_verification_with_restart_s": round(elapsed, 3),
        "same_key_replays": 2,
        "states": states,
        "final_version": 5,
        "incident": "detected",
    }


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        print(json.dumps(check(Path(folder).resolve() / "restart.db"), indent=2))
