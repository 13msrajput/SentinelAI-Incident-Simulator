"""Evaluate M6 incident promotion on fresh, independently seeded disposable runs."""

import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import time
from uuid import UUID, uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import text
from starlette.requests import Request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))


def evaluate(folder: Path) -> list[dict[str, object]]:
    from app.db import create_db
    from app.identity.access import Access
    from app.identity.models import Workspace
    from app.incidents.evidence import inspect
    from app.incidents.store import promote
    from app.telemetry.models import Command, Start
    from app.telemetry.simulator import control, start_run

    path = folder / "evaluation.db"
    os.environ["DATABASE_URL"] = "sqlite:///" + path.as_posix()
    command.upgrade(Config(str(ROOT / "backend/alembic.ini")), "head")
    engine = create_db(path)
    results = []
    # Schedule fixed before scoring. Only the harness sees the scenario schedule.
    schedules = [
        [],
        [(3, "database_pool_exhaustion")],
        [(3, "api_timeout")],
        [(3, "cpu_saturation")],
        [(3, "downstream_failure")],
        [(2, "database_pool_exhaustion"), (10, "database_pool_exhaustion")],
    ]
    for seed, schedule in enumerate(schedules, 73101):
        with engine.begin() as db:
            wid = uuid4()
            db.execute(
                text(
                    "INSERT INTO workspaces(id,name,kind) VALUES(:w,'Evaluation','private')"
                ),
                {"w": str(wid)},
            )
            request = Request({"type": "http", "headers": []})
            access = Access(
                db,
                request,
                None,
                None,
                Workspace(id=wid, name="Evaluation", role="demo"),
                int(time()) + 1800,
            )
            run = start_run(db, wid, Start(seed=seed))
            first_seen = {}
            duplicate_events = 0
            for step in range(1, 18):
                db.execute(
                    text(
                        "UPDATE simulation_runs SET last_tick=0 WHERE workspace_id=:w AND id=:r"
                    ),
                    {"w": str(wid), "r": str(run.id)},
                )
                scenario = dict(schedule).get(step)
                request.state.request_id = uuid4()
                cmd = Command(
                    version=run.version,
                    action="fault" if scenario else "tick",
                    scenario=scenario,
                    duration=4,
                )
                run = control(db, wid, run.id, cmd)
                promote(access, wid, run.id)
                count = text(
                    "SELECT count(*) FROM incident_events WHERE workspace_id=:w"
                )
                before = db.scalar(count, {"w": str(wid)})
                promote(access, wid, run.id)
                duplicate_events += db.scalar(count, {"w": str(wid)}) - before
                for iid in db.scalars(
                    text("SELECT id FROM incidents WHERE workspace_id=:w"),
                    {"w": str(wid)},
                ):
                    first_seen.setdefault(iid, step)
            groups = inspect(db, wid, UUID(str(run.id))).groups
            incidents = db.execute(
                text(
                    "SELECT id,detected,services,revision FROM incidents WHERE workspace_id=:w ORDER BY detected,id"
                ),
                {"w": str(wid)},
            ).all()
            # Evaluator labels are loaded only after the final operational decision.
            from app.telemetry.catalog import SCENARIOS

            labels = db.execute(
                text(
                    "SELECT start_step,end_step,scenario FROM simulation_faults WHERE workspace_id=:w ORDER BY start_step"
                ),
                {"w": str(wid)},
            ).all()
            matches = [0] * len(labels)
            extra = 0
            delays = []
            for i in incidents:
                tick = (i.detected - run.started) // 5
                matching = [
                    n
                    for n, l in enumerate(labels)
                    if l.start_step <= tick < l.end_step
                    and SCENARIOS[l.scenario][0] in json.loads(i.services)
                ]
                if len(matching) == 1:
                    matches[matching[0]] += 1
                    delays.append(
                        5 * (first_seen[i.id] - labels[matching[0]].start_step)
                    )
                else:
                    extra += 1
            events = db.execute(
                text("SELECT kind,payload FROM incident_events WHERE workspace_id=:w"),
                {"w": str(wid)},
            ).all()
            captures = [
                json.loads(e.payload)["snapshot"] for e in events if e.kind == "created"
            ]
            results.append(
                {
                    "seed": seed,
                    "scenarios": [l.scenario for l in labels],
                    "injections": len(labels),
                    "eligible": sum(g.state != "insufficient" for g in groups),
                    "abstained": sum(g.state == "insufficient" for g in groups),
                    "incidents": len(incidents),
                    "matched": sum(n > 0 for n in matches),
                    "missed": matches.count(0),
                    "unmatched": extra,
                    "splits": sum(max(0, n - 1) for n in matches),
                    "duplicate_replay_events": duplicate_events,
                    "creation_delay_simulated_seconds": delays,
                    "recovery_events": sum(e.kind == "recovery" for e in events),
                    "snapshots_with_model_and_metric": sum(
                        bool(
                            s["model_version"]
                            and s["group"]["candidates"][0]["signal"]["event_id"]
                        )
                        for s in captures
                    ),
                }
            )
    engine.dispose()
    return results


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        print(json.dumps(evaluate(Path(directory)), indent=2))
