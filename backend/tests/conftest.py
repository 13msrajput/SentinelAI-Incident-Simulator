from pathlib import Path

import pytest
from alembic.config import Config

from app.config import ROOT, Settings


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def native(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Settings, Config]:
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path.as_posix()}/native.db")
    monkeypatch.setenv("SENTINEL_PROFILE", "test")
    for key in ("AUTH_ISSUER", "AUTH_AUDIENCE", "AUTH_PUBLISHABLE_KEY"):
        monkeypatch.setenv(key, "")
    return Settings.load(), Config(str(ROOT / "backend/alembic.ini"))
