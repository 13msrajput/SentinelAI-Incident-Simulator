import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.config import Settings
from app.main import create_app


@asynccontextmanager
async def client_for(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1") as client,
    ):
        yield client


@pytest.mark.anyio
async def test_internal_error_is_correlated_and_redacted(
    native: tuple[Settings, Config],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def broken(_: object) -> bool:
        raise RuntimeError("private-internal-fixture")

    monkeypatch.setattr("app.api.v1.probes.schema_ready", broken)
    async with client_for(create_app(native[0])) as client:
        response = await client.get("/api/v1/ready")
        assert response.status_code == 500
        assert response.json()["request_id"] == response.headers["x-request-id"]
        assert "private-internal-fixture" not in response.text + caplog.text


@pytest.mark.anyio
async def test_revision_lifecycle(native: tuple[Settings, Config]) -> None:
    settings, config = native
    app = create_app(settings)
    async with client_for(app) as client:
        assert (await client.get("/api/v1/health")).status_code == 200
        failed = await client.get("/api/v1/ready")
        assert failed.status_code == 503 and not settings.database.exists()
        assert failed.headers["content-type"] == "application/problem+json"
        assert failed.json()["request_id"] == failed.headers["x-request-id"]
        assert str(settings.database) not in failed.text
        command.upgrade(config, "head")
        command.upgrade(config, "head")
        for path in ("health", "ready"):
            ok = await client.get("/api/v1/" + path)
            assert ok.status_code == 200
            assert ok.json() == {
                "status": "ok",
                "request_id": str(UUID(ok.headers["x-request-id"])),
            }
        with app.state.database.connect() as db:
            assert db.scalar(text("PRAGMA foreign_keys")) == 1
            assert db.scalar(text("PRAGMA journal_mode")) == "wal"
        command.downgrade(config, "base")
        assert (await client.get("/api/v1/ready")).status_code == 503
        assert (await client.get("/api/v1/health")).status_code == 200


@pytest.mark.anyio
async def test_public_boundary(
    native: tuple[Settings, Config], caplog: pytest.LogCaptureFixture
) -> None:
    app = create_app(native[0])
    async with client_for(app) as client:
        path = "/api/v1/health"
        secret = "private-fixture-value"
        for response, status in [
            (await client.get(path + "?token=" + secret), 422),
            (await client.get("/api/v1/workspaces/" + secret), 404),
            (await client.post(path), 405),
            (await client.post(path, content=secret), 413),
            (await client.get(path, headers={"Host": "example.org"}), 400),
        ]:
            assert response.status_code == status
            assert secret not in response.text
            assert response.json()["request_id"] == response.headers["x-request-id"]
        allowed = await client.get(path, headers={"Origin": native[0].origins[0]})
        assert allowed.headers["access-control-allow-origin"] == native[0].origins[0]
        assert (
            "access-control-allow-origin"
            not in (await client.get(path, headers={"Origin": "https://example.org"})).headers
        )
        records = [r.message for r in caplog.records if r.name == "sentinel.requests"]
        assert secret not in str(records)
        assert any(json.loads(r)["request_id"] == allowed.headers["x-request-id"] for r in records)
        # M2 adds private routes; the original anonymous probes still expose GET only.
        for probe in ("/api/v1/health", "/api/v1/ready"):
            assert set(app.openapi()["paths"][probe]) == {"get"}


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("SENTINEL_PROFILE", "public"),
        ("ALLOWED_ORIGINS", "*"),
        ("DATABASE_URL", "postgresql://user:secret@host/db"),
    ],
)
def test_fail_closed(monkeypatch: pytest.MonkeyPatch, key: str, value: str) -> None:
    monkeypatch.setenv(key, value)
    with pytest.raises(ValueError) as exc:
        Settings.load()
    assert value not in str(exc.value)
