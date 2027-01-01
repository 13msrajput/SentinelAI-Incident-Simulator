"""Use the exact guest workload from the constrained rehearsal on temporary SQLite."""

import argparse
import os
import runpy
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
from container_load import measure, summarize

harness = runpy.run_path(str(Path(__file__).with_name("measure-investigation.py")))


class Native:
    def __init__(self, path, pid, client, mode):
        self.path, self.pid, self.client, self.mode = path, pid, client, mode

    def resources(self, workspace):
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as db:
            print(
                "Events in soak",
                db.execute(
                    "SELECT COUNT(*) FROM telemetry_events WHERE workspace_id=?",
                    (str(workspace),),
                ).fetchone()[0],
            )
            print(
                "Database bytes",
                db.execute("PRAGMA page_count").fetchone()[0]
                * db.execute("PRAGMA page_size").fetchone()[0],
            )
        print("Native process", harness["harness"]["counters"](self.pid), flush=True)


def run_imports(path):
    from alembic import command
    from alembic.config import Config

    os.environ.update(
        SENTINEL_PROFILE="test",
        AI_MODE="deterministic",
        DATABASE_URL="sqlite:///" + path.as_posix(),
        AUTH_ISSUER="",
        AUTH_AUDIENCE="",
        AUTH_PUBLISHABLE_KEY="",
    )
    command.upgrade(Config("backend/alembic.ini"), "head")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend/tests"))
    from container_private import exercise
    from issuer_fixture import Issuer

    issuer = Issuer()
    try:
        exercise(issuer, "http://127.0.0.1")
    finally:
        issuer.client.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--mode",
        choices=["paired", "reads", "fixed", "imports", "soak"],
        default="paired",
    )
    args = parser.parse_args()
    with TemporaryDirectory() as folder:
        path = Path(folder).resolve() / "pair.db"
        if args.mode == "imports":
            run_imports(path)
            sys.exit(0)
        with (
            harness["server"](path) as (server, pid, startup),
            httpx.Client(
                base_url=server.base_url,
                trust_env=False,
                timeout=5,
                limits=httpx.Limits(keepalive_expiry=2),
            ) as client,
        ):
            print("Native startup including migration seconds", startup)
            ready = []
            for _ in range(60):
                start = time.perf_counter()
                client.get("/ready").raise_for_status()
                ready.append((time.perf_counter() - start) * 1000)
            print("Readiness", summarize(ready), flush=True)
            measure(Native(path, pid, client, args.mode))
