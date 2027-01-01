import secrets

import pytest
from sqlalchemy import URL

from app.config import Settings
from app.db import create_db


@pytest.fixture
def deployed(monkeypatch):
    ref = "a" * 20
    secret = secrets.token_hex(18)
    url = URL.create(
        "postgresql+psycopg",
        "sentinel_api." + ref,
        secret,
        "aws-0-ap-south-1.pooler.supabase.com",
        5432,
        "postgres",
    )
    for key, value in {
        "SENTINEL_PROFILE": "public",
        "API_HOST": "demo.onrender.com",
        "ALLOWED_ORIGINS": "https://sentinel.vercel.app",
        "AUTH_ISSUER": f"https://{ref}.supabase.co/auth/v1",
        "AUTH_PUBLISHABLE_KEY": "sb_publishable_" + secrets.token_urlsafe(14),
        "AUTH_AUDIENCE": "authenticated",
        "DATABASE_URL": url.render_as_string(hide_password=False),
    }.items():
        monkeypatch.setenv(key, value)
    return url


def test_managed_transport_and_role_separation(deployed):
    settings = Settings.load()
    assert settings.database.query == {
        "sslmode": "verify-full",
        "sslrootcert": "/etc/secrets/ca.crt",
    }
    assert deployed.password not in repr(settings)
    assert settings.provider and not settings.local_inference
    with pytest.raises(ValueError, match="role"):
        create_db(settings.database, migrate=True)
    with pytest.raises(ValueError, match="role"):
        create_db(deployed.set(username="sentinel_migrate." + "a" * 20))


@pytest.mark.parametrize(
    "key,value",
    [
        ("AI_MODE", "local_llm"),
        ("API_HOST", "demo.onrender.com.example.org"),
        ("ALLOWED_ORIGINS", "https://*.vercel.app"),
        ("ALLOWED_ORIGINS", "http://demo.vercel.app"),
        ("ALLOWED_ORIGINS", "https://demo.vercel.app/login"),
        ("AUTH_ISSUER", "https://other.supabase.co/auth/v1"),
        ("AUTH_PUBLISHABLE_KEY", "sb_secret_invalid"),
        ("DATABASE_URL", "sqlite:///test.db"),
    ],
)
def test_reject_unsafe_deployment(deployed, key, value, monkeypatch):
    monkeypatch.setenv(key, value)
    with pytest.raises(ValueError) as exc:
        Settings.load()
    assert value not in str(exc.value)
    assert deployed.password not in str(exc.value)


def test_reject_database_overrides(deployed, monkeypatch):
    for invalid in (
        deployed.set(query={"sslmode": "disable"}),
        deployed.set(username="postgres"),
        deployed.set(port=6543),
        deployed.set(host="pg"),
    ):
        monkeypatch.setenv("DATABASE_URL", invalid.render_as_string(hide_password=False))
        with pytest.raises(ValueError):
            Settings.load()
