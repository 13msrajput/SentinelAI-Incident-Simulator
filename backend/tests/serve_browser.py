"""Serve the API against a disposable database and an isolated provider transport."""

import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import time
from uuid import uuid4

import uvicorn
from alembic import command
from alembic.config import Config

if __name__ == "__main__":
    with TemporaryDirectory(prefix="sentinel-browser-") as folder:
        path = Path(folder) / "browser.db"
        os.environ.update(
            SENTINEL_PROFILE="test",
            AUTH_ISSUER="",
            AUTH_AUDIENCE="",
            AUTH_PUBLISHABLE_KEY="",
            DATABASE_URL=f"sqlite:///{path.as_posix()}",
            ALLOWED_ORIGINS="http://127.0.0.1:5181",
        )
        command.upgrade(Config("backend/alembic.ini"), "head")
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from issuer_fixture import Issuer

        from app.main import create_app

        issuer = Issuer()
        api = create_app()
        api.state.provider = issuer.provider
        # Only the test runner can read the synthetic SDK responses. No HTTP fixture route.
        sessions = [issuer.session() for _ in range(5)]
        subject, session_id = str(uuid4()), str(uuid4())
        sessions.append(issuer.session(sub=subject, session_id=session_id))
        renewal = issuer.session(sub=subject, session_id=session_id, exp=int(time()) + 1800)
        renewal["expires_at"] = int(time()) + 1800
        sessions.append(renewal)
        (path.parent / "provider.json").write_text(json.dumps(sessions), encoding="utf-8")
        print(f"Browser fixture: {path.parent.name}", flush=True)
        uvicorn.run(
            api,
            app_dir="backend",
            host="127.0.0.1",
            port=8011,
            access_log=False,
            proxy_headers=False,
            limit_concurrency=32,
        )
        issuer.client.close()
