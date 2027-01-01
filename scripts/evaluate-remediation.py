"""Disposable native benchmark with explicit negative controls and no external identity."""

import json
import runpy
import sqlite3
from collections import defaultdict
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter, time
from uuid import UUID, uuid4

from fastapi import Request

ROOT = Path(__file__).resolve().parents[1]
harness = runpy.run_path(str(ROOT / "scripts/measure-investigation.py"))
POOL = "database_pool_exhaustion"
CASES = [
    ("restore", POOL),
    ("restore", "cpu_saturation"),
    ("restore", "memory_pressure"),
    ("restore", "traffic_spike"),
    ("ambiguous", "database_query_latency"),
    ("unsupported", "payment_failure"),
    ("reject", POOL),
    ("expired", POOL),
    ("paused", POOL),
    ("missing", POOL),
    ("partial", POOL),
    ("failed", POOL),
]


def details(s):
    return {
        key: round(value, 4) if isinstance(value, float) else value
        for key, value in s.items()
        if key not in ("sources", "at", "received")
    }


def measure(folder):
    # The existing harness adds the serving package directory to sys.path.
    from app.db import create_db
    from app.identity.access import Access, transaction
    from app.identity.models import Profile
    from app.incidents.store import get
    from app.remediation.policy import preview
    from app.telemetry.catalog import SCENARIOS

    samples = defaultdict(list)
    report = []
    workers = []
    for group in range(2):
        path = folder / f"review-{group}.db"
        with (
            harness["server"](path) as (c, pid, startup),
            closing(sqlite3.connect(path)) as db,
        ):
            engine = create_db(path)

            def size():
                return (
                    db.execute("PRAGMA page_count").fetchone()[0]
                    * db.execute("PRAGMA page_size").fetchone()[0]
                )

            start_size = size()
            guest = c.post("/demo-sessions").raise_for_status().json()
            unauthorized = {"Authorization": "Bearer " + guest["token"]}

            def call(name, method, route, expected=None, **kw):
                start = perf_counter()
                res = c.request(method, route, **kw)
                ms = (perf_counter() - start) * 1000
                if expected:
                    assert res.status_code == expected, (name, res.status_code)
                else:
                    res.raise_for_status()
                samples[name].append(ms)
                samples["all_http"].append(ms)
                return res.json()

            for index in range(group * 6, group * 6 + 6):
                kind, scenario = CASES[index]
                seed = 9100 + index
                wid = call(
                    "workspace", "POST", "/workspaces", json={"name": f"Trial {index}"}
                )["id"]
                base = "/workspaces/" + wid
                run = call(
                    "start", "POST", base + "/simulation-runs", json={"seed": seed}
                )
                sim = base + "/simulation-runs/" + run["id"]
                call(
                    "inject",
                    "POST",
                    sim,
                    json={
                        "version": 1,
                        "action": "fault",
                        "scenario": scenario,
                        "duration": 12,
                    },
                )
                queue = base + "/environments/commerce/incidents"
                items = call("incidents", "GET", queue)["items"]
                assert items, (seed, scenario)
                iid = items[0]["id"]
                url = queue + "/" + iid + "/remediations"
                if kind == "missing":
                    with db:
                        db.execute(
                            "DELETE FROM telemetry_events WHERE workspace_id=? "
                            "AND metric='pool_utilization'",
                            (wid,),
                        )
                view = call("dry_run", "GET", url)
                plan = view["recommendation"]
                target = plan["target"] if plan else None
                case = {
                    "seed": seed,
                    "scenario": scenario,
                    "control": kind,
                    "target": target,
                    "policy": view["policy"]["decision"],
                    "reason": view["policy"]["reason"],
                }
                report.append(case)
                # Separately time the production policy and a committed security receipt.
                # Use only the fixture owner and its disposable local database.
                with transaction(engine) as conn:
                    user = db.execute(
                        "SELECT profile_id FROM memberships WHERE workspace_id=?",
                        (wid,),
                    ).fetchone()[0]
                    req = Request({"type": "http", "state": {"request_id": uuid4()}})
                    a = Access(
                        conn,
                        req,
                        Profile(id=UUID(user), display_name="Trial"),
                        None,
                        None,
                        int(time()) + 60,
                    )
                    i = get(a, UUID(wid), "commerce", iid)
                    start = perf_counter()
                    verdict = preview(a, UUID(wid), i)
                    samples["policy_with_evidence"].append(
                        (perf_counter() - start) * 1000
                    )
                    assert verdict.digest == view["digest"]
                    start = perf_counter()
                    a.event("benchmark.receipt", UUID(wid), UUID(iid))
                samples["receipt_and_commit"].append((perf_counter() - start) * 1000)
                if kind in {"ambiguous", "unsupported", "missing"}:
                    assert not target and case["policy"] == "deny"
                    continue
                assert target == SCENARIOS[scenario][0]
                case["before"] = details(plan["before"])
                rec = call(
                    "propose",
                    "POST",
                    url,
                    json={
                        "request_key": str(uuid4()),
                        "action": plan["action"],
                        "digest": view["digest"],
                    },
                )
                path_api = url + "/" + rec["id"]

                def command(rec, op):
                    return {
                        "operation": op,
                        "digest": rec["digest"],
                        "revision": rec["revision"],
                        "request_key": str(uuid4()),
                        "reason": "Reviewed measured service pressure",
                    }

                call(
                    "unauthorized",
                    "POST",
                    path_api,
                    404,
                    headers=unauthorized,
                    json=command(rec, "approve"),
                )
                call("premature", "POST", path_api, 409, json=command(rec, "release"))
                if kind == "reject":
                    rec = call("reject", "POST", path_api, json=command(rec, "reject"))
                    call(
                        "after_rejection",
                        "POST",
                        path_api,
                        409,
                        json=command(rec, "release"),
                    )
                    case["result"] = rec["state"]
                    continue
                rec = call("approve", "POST", path_api, json=command(rec, "approve"))
                release = command(rec, "release")
                if kind == "expired":
                    with db:
                        db.execute(
                            "UPDATE remediations SET expires=0 WHERE workspace_id=?",
                            (wid,),
                        )
                    rec = call("expired", "POST", path_api, json=release)
                    assert rec["state"] == "expired"
                    case["result"] = rec["state"]
                    continue
                if kind == "paused":
                    call("pause", "POST", sim, json={"version": 2, "action": "pause"})
                    call("after_pause", "POST", path_api, 409, json=release)
                    case["result"] = "denied"
                    continue
                rec = call("release", "POST", path_api, json=release)
                assert rec["state"] == "verifying"
                start = perf_counter()
                assert call("replay", "POST", path_api, json=release) == rec
                case["effect_ms"] = round(rec["history"][-1]["facts"]["duration_ms"], 3)
                for version in [3, 4]:
                    # Advance only the wall-clock throttle of this disposable simulator.
                    with db:
                        db.execute(
                            "UPDATE simulation_runs SET last_tick=0 WHERE workspace_id=?",
                            (wid,),
                        )
                    call(
                        "tick", "POST", sim, json={"version": version, "action": "tick"}
                    )
                if kind in {"partial", "failed"}:
                    with db:
                        db.execute(
                            "UPDATE telemetry_events SET message='degraded' WHERE "
                            "type='health' AND workspace_id=? AND occurred_us>=? "
                            "AND (?='failed' OR service_id='gateway')",
                            (wid, (run["started"] + 10) * 1000000, kind),
                        )
                rec = call("verify", "POST", path_api, json=command(rec, "verify"))
                case["observation_wall_ms"] = round((perf_counter() - start) * 1000, 3)
                outcome = rec["history"][-1]["facts"]["verification"]
                expected = {"partial": "partial", "failed": "not_verified"}.get(
                    kind, "verified"
                )
                assert outcome["status"] == expected, (kind, outcome["status"])
                case.update(
                    result=outcome["status"],
                    after=[details(s) for s in outcome["samples"]],
                    failed_services=outcome["failed_services"],
                )
                assert db.execute(
                    "SELECT version FROM simulation_runs WHERE workspace_id=?", (wid,)
                ).fetchone() == (5,)
                assert db.execute(
                    "SELECT count(*) FROM remediation_events WHERE workspace_id=? "
                    "AND state='verifying'",
                    (wid,),
                ).fetchone() == (1,)
            workers.append(
                {
                    "startup_s": startup,
                    "db_growth_bytes": size() - start_size,
                    "peak_mib": round(
                        harness["harness"]["counters"](pid)["PeakWorkingSet64"]
                        / 1048576,
                        2,
                    ),
                }
            )
            engine.dispose()
    return {
        "cases": report,
        "workers": workers,
        "latency": {
            k: {**harness["harness"]["summary"](v), "max_ms": round(max(v), 2)}
            for k, v in samples.items()
        },
    }


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        print(json.dumps(measure(Path(directory)), indent=2))
