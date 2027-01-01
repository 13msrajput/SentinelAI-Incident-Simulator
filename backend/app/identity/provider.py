"""Verify provider access tokens. Only operator configuration chooses an upstream."""

from __future__ import annotations

from dataclasses import dataclass
from threading import Lock
from time import monotonic
from typing import TYPE_CHECKING
from uuid import UUID

from fastapi import HTTPException

from app.config import ProviderConfig

if TYPE_CHECKING:
    import httpx
    import jwt


@dataclass(frozen=True)
class Identity:
    issuer: str
    subject: str
    session_id: str
    expires_at: int


class Provider:
    def __init__(self, config: ProviderConfig | None, client: httpx.Client | None):
        self.config = config
        self.client = client
        self.keys: dict[str, jwt.PyJWK] = {}
        self.fetched = float("-inf")
        self.attempted = float("-inf")
        self.lock = Lock()

    def close(self) -> None:
        if self.client is not None:
            self.client.close()
            self.client = None

    def _key(self, kid: str, config: ProviderConfig) -> jwt.PyJWK:
        import httpx
        import jwt

        with self.lock:
            if self.client is None:
                self.client = httpx.Client(timeout=4, trust_env=False, follow_redirects=False)
            now = monotonic()
            if now - self.fetched < 300 and kid in self.keys:
                return self.keys[kid]
            if now - self.attempted >= 10:
                self.attempted = now
                try:
                    response = self.client.get(config.issuer + "/.well-known/jwks.json")
                    response.raise_for_status()
                    candidates = response.json()["keys"]
                    if not isinstance(candidates, list) or len(candidates) > 32:
                        raise ValueError
                    keys = {
                        k["kid"]: jwt.PyJWK(k, algorithm=config.algorithm)
                        for k in candidates
                        if k.get("alg") == config.algorithm and k.get("use", "sig") == "sig"
                    }
                    self.keys, self.fetched = keys, now
                except (
                    httpx.HTTPError,
                    ValueError,
                    TypeError,
                    KeyError,
                    AttributeError,
                    jwt.PyJWTError,
                ):
                    raise HTTPException(503) from None
            if now - self.fetched >= 300:
                raise HTTPException(503)
            if kid not in self.keys:
                raise HTTPException(401)
            return self.keys[kid]

    def verify(self, token: str) -> Identity:
        config = self.config
        if not config:
            raise HTTPException(503)
        import jwt

        try:
            header = jwt.get_unverified_header(token)
            kid = header.get("kid")
            if (
                header.get("alg") != config.algorithm
                or not isinstance(kid, str)
                or not 1 <= len(kid) <= 128
                or header.get("crit")
            ):
                raise ValueError
            claims = jwt.decode(
                token,
                self._key(kid, config).key,
                algorithms=[config.algorithm],
                audience=config.audience,
                issuer=config.issuer,
                options={
                    "strict_aud": True,
                    "require": [
                        "exp",
                        "iat",
                        "sub",
                        "aud",
                        "iss",
                        "session_id",
                        "role",
                        "is_anonymous",
                    ],
                },
            )
            if (
                claims["role"] != "authenticated"
                or claims["is_anonymous"] is not False
                or type(claims["exp"]) is not int
                or type(claims["iat"]) is not int
                or claims["iat"] >= claims["exp"]
                or ("nbf" in claims and type(claims["nbf"]) is not int)
            ):
                raise ValueError
            return Identity(
                config.issuer,
                str(UUID(claims["sub"])),
                str(UUID(claims["session_id"])),
                claims["exp"],
            )
        except (
            jwt.PyJWTError,
            ValueError,
            TypeError,
            AttributeError,
            OverflowError,
            RecursionError,
        ):
            raise HTTPException(401) from None

    def confirmed_name(self, token: str, identity: Identity) -> str:
        import httpx

        if not self.config or not self.client:
            raise HTTPException(503)
        try:
            settings = self.client.get(
                self.config.issuer + "/settings", headers={"apikey": self.config.publishable_key}
            )
            settings.raise_for_status()
            if settings.json().get("mailer_autoconfirm") is not False:
                raise HTTPException(503)
            response = self.client.get(
                self.config.issuer + "/user",
                headers={"Authorization": "Bearer " + token, "apikey": self.config.publishable_key},
            )
            if response.status_code in (401, 403):
                raise HTTPException(401)
            response.raise_for_status()
            user = response.json()
            if user.get("id") != identity.subject or not user.get("email_confirmed_at"):
                raise HTTPException(403)
            name = (user.get("user_metadata") or {}).get("full_name")
            return name.strip()[:80] if isinstance(name, str) else ""
        except (httpx.HTTPError, ValueError, AttributeError):
            raise HTTPException(503) from None
