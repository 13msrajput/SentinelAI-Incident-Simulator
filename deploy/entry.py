"""Container-only entry point. Alembic never runs as part of worker startup."""

import os
import sys
from http.client import HTTPConnection


def main() -> None:
    profile = os.environ.get("SENTINEL_PROFILE")
    if profile not in {"public", "rehearsal"}:
        raise SystemExit("Unsupported container profile")
    port = int(os.environ["PORT"])
    (action,) = sys.argv[1:]
    if action == "probe":
        probe = HTTPConnection("127.0.0.1", port, timeout=5)
        probe.request("GET", "/api/v1/ready", headers={"Host": os.environ["API_HOST"]})
        raise SystemExit(int(probe.getresponse().status != 200))
    if action == "migrate":
        from pathlib import Path

        from alembic import command
        from alembic.config import Config
        from app.config import Settings
        from app.db import create_db

        try:
            command.upgrade(Config("alembic.ini"), "head")
            engine = create_db(Settings.load().database, migrate=True)
            with engine.begin() as db:
                if db.exec_driver_sql("SELECT current_schema()").scalar() != "sentinel":
                    raise ValueError
                if not db.exec_driver_sql(
                    "SELECT to_regprocedure('sentinel.admit(text)')"
                ).scalar():
                    db.exec_driver_sql(
                        Path("001_access.sql").read_text(),
                        execution_options={"no_parameters": True},
                    )
            engine.dispose()
        except Exception:  # noqa: BLE001 - omit migration parameters and driver diagnostics
            raise SystemExit(
                "Migration failed. Check the schema and migration role."
            ) from None
        return
    if action != "serve":
        raise SystemExit("Unknown operation")
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=port,
        workers=1,
        proxy_headers=False,
        server_header=False,
        access_log=False,
        timeout_graceful_shutdown=20,
        limit_concurrency=32,
    )


if __name__ == "__main__":
    main()
