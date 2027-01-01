"""Record only a new disposable commerce run. No existing DB or external identity."""

import json
import os
import runpy
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
if ROOT != Path.cwd() or not __debug__:
    raise SystemExit("Use the repository root and a non-optimized Python interpreter.")
server = runpy.run_path("scripts/measure-investigation.py")["server"]
SCENARIOS = {
    "database_pool_exhaustion": ("database", 42),
    "cpu_saturation": ("checkout", 42),
    "memory_pressure": ("product", 42),
}


def capture(scenario: str, folder: Path) -> None:
    service, seed = SCENARIOS[scenario]
    data: dict[str, Any] = {
        "reviewer": "scripted test operator",
        "scenario": scenario,
        "service": service,
        "seed": seed,
        "changes": [],
    }
    with TemporaryDirectory() as tmp:
        path = Path(tmp).resolve() / "replay.db"
        with server(path) as (c, _, _):

            def req(method: str, url: str, **kwargs: Any) -> dict[str, Any]:
                r = c.request(method, url, **kwargs)
                if r.status_code >= 400:
                    raise RuntimeError((method, url.split("/")[-1], r.status_code))
                payload = r.json()
                if not isinstance(payload, dict):
                    raise TypeError("Expected an object response")
                return payload

            def post(url: str, **kwargs: Any) -> dict[str, Any]:
                return req("POST", url, json=kwargs)

            def get(url: str, **params: Any) -> dict[str, Any]:
                return req("GET", url, params=params)

            wid = post("/workspaces", name="Recorded commerce simulation")["id"]
            base = "/workspaces/" + wid
            run = post(base + "/simulation-runs", seed=seed)
            data["initial"] = run
            sim = base + "/simulation-runs/" + run["id"]

            def step(fault: bool = False) -> None:
                nonlocal run
                time.sleep(5.1)
                v = run["version"]
                body = (
                    {"action": "fault", "scenario": scenario, "duration": 12}
                    if fault
                    else {"action": "tick"}
                )
                run = post(sim, version=v, **body)
                assert run["version"] == v + 1

            for n in range(1, 17):
                step(n == 12)
                if n % 4 == 0:
                    print(scenario, n, flush=True)
            q = {"run_id": run["id"], "minutes": 15}
            cases = base + "/environments/commerce/incidents"
            items = get(cases)["items"]
            print("queue", len(items), flush=True)
            case = next(i for i in items if service in i["services"])
            route = cases + "/" + case["id"]

            def edit(kind: str, **fields: Any) -> dict[str, Any]:
                revision = get(route)["incident"]["revision"]
                d = post(
                    route + "/commands",
                    revision=revision,
                    change=dict(kind=kind, **fields),
                )
                data["changes"].append(
                    [
                        run["step"],
                        kind,
                        d["incident"]["status"],
                        d["incident"]["revision"],
                    ]
                )
                return d

            def move(destination: str, reason: str) -> dict[str, Any]:
                return edit("transition", destination=destination, reason=reason)

            move("acknowledged", "Simulator alert received in the review fixture")
            edit(
                "assignment",
                owner="self",
                reason="Assign the synthetic incident reviewer",
            )
            move("investigating", "Inspect correlated errors and dependency paths")
            snap = edit("snapshot")
            data["snapshot"] = snap["latest_snapshot"]
            jobs = route + "/investigations"
            job = post(
                jobs,
                id=str(uuid4()),
                revision=snap["incident"]["revision"],
                snapshot=snap["snapshot_revision"],
            )
            data["report"] = post(jobs + "/" + job["id"] + "/finish")
            assert data["report"]["state"] == "complete"
            data["graph"] = get(base + "/investigation", **q)
            data["impact"] = get(base + "/investigation/impact/" + service, **q)
            move("mitigating", "Evaluate the scoped commerce restore proposal")
            url = route + "/remediations"
            view = get(url)
            print(
                "policy",
                view["policy"]["decision"],
                view["policy"]["reason"],
                flush=True,
            )
            plan = view["recommendation"]
            assert plan and plan["target"] == service
            data["view"] = view
            rec = post(
                url,
                action=plan["action"],
                request_key=str(uuid4()),
                digest=view["digest"],
            )
            assert rec["state"] == "awaiting_approval"
            endpoint = url + "/" + rec["id"]

            def decision(op: str) -> dict[str, Any]:
                return {
                    "operation": op,
                    "digest": rec["digest"],
                    "revision": rec["revision"],
                    "request_key": str(uuid4()),
                    "reason": "Synthetic fixture checking scoped simulator recovery",
                }

            rec = post(endpoint, **decision("approve"))
            assert rec["state"] == "approved"
            command = decision("release")
            rec = post(endpoint, **command)
            assert rec["state"] == "verifying" and post(endpoint, **command) == rec
            run = get(base + "/telemetry/catalog", environment_id="commerce")["run"]
            assert run["step"] == 17
            step()
            step()
            rec = post(endpoint, **decision("verify"))
            print("decision", rec["state"], flush=True)
            data["receipt"] = rec
            assert rec["state"] == "succeeded"
            move(
                "resolved",
                "Simulator recovery verified across three complete observations",
            )
            edit(
                "postmortem",
                stage="final",
                summary="Simulated service degradation and recovery",
                contributing_factors="Pressure and dependency errors in the sampled intervals",
                lessons="Verify fresh observations before resolving",
                follow_up="Review alert thresholds on subsequent simulations",
            )
            move("closed", "Review completed after the recorded recovery")
            for _ in range(4):
                step()
            data["timeline"] = get(route + "/timeline")
            data["incident"] = get(route)["incident"]
            data["pred"] = get(
                base + "/predictions", service_id=service, run_id=run["id"]
            )
            data["models"] = get(base + "/models")
            data["detector"] = get(base + "/detection/model")
            data["scores"] = {
                s: get(base + "/detection/timeline", service_id=s, **q)["items"]
                for s in sorted(set(case["services"]) | {service})
            }
            data["final"] = post(sim, action="stop", version=run["version"])
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
                db.execute("PRAGMA query_only=ON")
                data["events"] = [
                    json.loads(row[0])
                    for row in db.execute(
                        "select document from telemetry_events where workspace_id=? and run_id=? order by occurred_us,service_id,event_id",
                        (wid, run["id"]),
                    )
                ]
            print("events", len(data["events"]), flush=True)
        with (folder / (scenario + ".json")).open("x", encoding="utf8") as f:
            json.dump(data, f)


if __name__ == "__main__":
    os.environ.update(AI_MODE="deterministic", OLLAMA_BASE_URL="")
    folder = ROOT / ".local/replay-check/raw"
    folder.mkdir(parents=True, exist_ok=True)
    for scenario in sys.argv[1:] or SCENARIOS:
        capture(scenario, folder)
