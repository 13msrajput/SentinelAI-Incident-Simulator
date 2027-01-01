import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import dotenv_values
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError

ROOT = Path(__file__).resolve().parents[2]
OLLAMA_LOOPBACK = "http://127.0.0.1:11434"


@dataclass(frozen=True)
class ProviderConfig:
    issuer: str
    audience: str
    publishable_key: str
    algorithm: str


@dataclass(frozen=True)
class Settings:
    database: Path | URL = field(repr=False)
    origins: tuple[str, ...]
    provider: ProviderConfig | None = None
    local_inference: bool = False
    host: str | None = None

    @classmethod
    def deployment(cls, profile: str) -> "Settings":
        # Never inherit the native .env, even when running release tools from the checkout.
        env = os.environ
        public = profile == "public"
        host = env.get("API_HOST", "")
        origin = env.get("ALLOWED_ORIGINS", "")
        if (
            not re.fullmatch(r"[a-z0-9][a-z0-9-]*\.onrender\.com", host)
            or not re.fullmatch(r"https://[a-z0-9][a-z0-9-]*\.vercel\.app", origin)
            or env.get("AI_MODE", "deterministic") != "deterministic"
            or env.get("OLLAMA_BASE_URL")
        ):
            raise ValueError("Invalid deployment origin or inference mode.")
        try:
            url = make_url(env["DATABASE_URL"])
            if (
                url.drivername != "postgresql+psycopg"
                or not url.password
                or url.port != 5432
                or url.query
                or url.database != ("postgres" if public else "rehearsal")
            ):
                raise ValueError
            if public:
                if not re.fullmatch(r"aws-\d+-[a-z0-9-]+\.pooler\.supabase\.com", url.host or ""):
                    raise ValueError
                user, ref = (url.username or "").split(".")
                if not re.fullmatch(r"[a-z0-9]{20}", ref) or env.get("AUTH_ISSUER") != (
                    f"https://{ref}.supabase.co/auth/v1"
                ):
                    raise ValueError
                url = url.update_query_dict(
                    {"sslmode": "verify-full", "sslrootcert": "/etc/secrets/ca.crt"}
                )
            else:
                if url.host != "pg":
                    raise ValueError
                user = url.username or ""
            if user not in {"sentinel_api", "sentinel_migrate"}:
                raise ValueError
        except (ArgumentError, KeyError, ValueError):
            raise ValueError("Invalid deployment database configuration.") from None
        provider = cls.identity(dict(os.environ))
        if public and not provider:
            raise ValueError("Missing managed identity.")
        return cls(url, (origin,), provider, host=host)

    @classmethod
    def load(cls) -> "Settings":
        profile = os.environ.get("SENTINEL_PROFILE", "local")
        if profile in {"public", "rehearsal"}:
            return cls.deployment(profile)
        env = {**dotenv_values(ROOT / ".env"), **os.environ}
        ai_mode = env.get("AI_MODE") or "deterministic"
        if (
            ai_mode not in {"deterministic", "local_llm"}
            or (env.get("OLLAMA_BASE_URL") or OLLAMA_LOOPBACK) != OLLAMA_LOOPBACK
        ):
            raise ValueError("Invalid local inference configuration.")
        if env.get("SENTINEL_PROFILE", "local") not in {"local", "test"}:
            raise ValueError("Select a supported native profile.")
        try:
            url = make_url(env.get("DATABASE_URL") or "sqlite:///.local/sentinel.db")
            if (
                url.drivername != "sqlite"
                or not url.database
                or url.host
                or url.username
                or url.password
                or url.query
                or url.database == ":memory:"
            ):
                raise ValueError
            database = (ROOT / url.database).resolve()
            origins = tuple(
                x.strip()
                for x in (env.get("ALLOWED_ORIGINS") or "http://127.0.0.1:5173").split(",")
            )
            for origin in origins:
                parsed = urlsplit(origin)
                if (
                    parsed.hostname not in {"localhost", "127.0.0.1", "::1"}
                    or parsed.scheme not in {"http", "https"}
                    or parsed.username is not None
                    or parsed.password is not None
                    or parsed.path
                    or parsed.query
                    or parsed.fragment
                    or parsed.port == 0
                ):
                    raise ValueError
        except (ArgumentError, OSError, ValueError):
            raise ValueError("Invalid local database or browser origin configuration.") from None
        return cls(database, origins, cls.identity(env), ai_mode == "local_llm")

    @staticmethod
    def identity(env: dict[str, str | None]) -> ProviderConfig | None:
        issuer = env.get("AUTH_ISSUER") or ""
        audience = env.get("AUTH_AUDIENCE") or ""
        key = env.get("AUTH_PUBLISHABLE_KEY") or ""
        algorithm = env.get("AUTH_ALGORITHM") or "ES256"
        if not any((issuer, audience, key)):
            return None
        if (
            not re.fullmatch(r"https://[a-z0-9-]+\.supabase\.co/auth/v1", issuer)
            or audience != "authenticated"
            or algorithm not in {"ES256", "RS256"}
            or not re.fullmatch(r"sb_publishable_[A-Za-z0-9_-]{8,256}", key)
        ):
            raise ValueError("Invalid managed identity configuration.")
        return ProviderConfig(issuer, audience, key, algorithm)
