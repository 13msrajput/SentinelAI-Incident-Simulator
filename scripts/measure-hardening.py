"""Windows, one native worker, disposable signed fixture. No provider traffic."""

import json
import runpy
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from time import perf_counter
from uuid import uuid4

harness = runpy.run_path(str(Path(__file__).with_name("measure-investigation.py")))


def measure(path: Path) -> dict:
    with (
        harness["server"](path) as (client, pid, _),
        closing(sqlite3.connect(path)) as db,
    ):
        wid = (
            client.post("/workspaces", json={"name": "Trial"})
            .raise_for_status()
            .json()["id"]
        )
        base = "/workspaces/" + wid
        run = (
            client.post(base + "/simulation-runs", json={"seed": 42})
            .raise_for_status()
            .json()
        )
        rid = run["id"]
        run_url = base + "/simulation-runs/" + rid
        for step in range(1, 13):
            # Advance only the disposable wall-clock fixture between accepted steps.
            with db:
                db.execute("UPDATE simulation_runs SET last_tick=0 WHERE id=?", (rid,))
            body = {"action": "tick", "version": run["version"]}
            if step == 10:
                body.update(action="fault", scenario="database_pool_exhaustion")
            run = client.post(run_url, json=body).raise_for_status().json()
            assert run["step"] == step

        cases = base + "/environments/commerce/incidents"
        case = client.get(cases).raise_for_status().json()["items"][0]
        jobs = cases + "/" + case["id"] + "/investigations"
        job = str(uuid4())
        start = perf_counter()
        client.post(
            jobs, json={"id": job, "revision": case["revision"]}
        ).raise_for_status()
        result = client.post(jobs + "/" + job + "/finish").raise_for_status().json()
        investigation_ms = (perf_counter() - start) * 1000
        assert result["state"] == "complete"
        routes = ["/overview", "/investigation", "/logs", "/investigation"]

        def read(index: int) -> list:
            barrier.wait(timeout=10)
            start = perf_counter()
            response = client.get(
                base + routes[index], params={"run_id": rid, "minutes": 1}
            )
            elapsed = (perf_counter() - start) * 1000
            response.raise_for_status()
            return [routes[index], response.status_code, round(elapsed, 3)]

        rows = []
        with ThreadPoolExecutor(max_workers=4) as pool:
            for width in (1, 4):
                barrier = Barrier(width)
                for _ in range(12):
                    rows.append(list(pool.map(read, range(width))))
        sql = (
            "SELECT MAX(occurred_us) FROM telemetry_events "
            "WHERE workspace_id=? AND environment_id='commerce' AND run_id=?"
        )
        plan = [r[-1] for r in db.execute("EXPLAIN QUERY PLAN " + sql, (wid, rid))]
        sql_ms = []
        for _ in range(60):
            start = perf_counter()
            assert db.execute(sql, (wid, rid)).fetchone()[0]
            sql_ms.append(round((perf_counter() - start) * 1000, 4))
        peak = harness["harness"]["counters"](pid)["PeakWorkingSet64"]
        return {
            "telemetry": db.execute("SELECT count(*) FROM telemetry_events").fetchone()[
                0
            ],
            "peak_mib": round(peak / 1048576, 2),
            "investigation_ms": round(investigation_ms, 2),
            "waves_ms": rows,
            "plan": plan,
            "sql_ms": sql_ms,
        }


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        print(json.dumps(measure(Path(folder) / "trial.db")))
