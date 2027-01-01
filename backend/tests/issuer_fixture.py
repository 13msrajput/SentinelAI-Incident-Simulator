"""Isolated provider transport for tests. The serving application never imports this module."""

import json
from secrets import token_urlsafe
from time import time
from uuid import uuid4

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import ec

from app.config import ProviderConfig
from app.identity.provider import Provider


class Issuer:
    def __init__(self) -> None:
        self.config = ProviderConfig(
            "https://identity.invalid/auth/v1",
            "authenticated",
            "sb_publishable_" + token_urlsafe(12),
            "ES256",
        )
        self.kid = str(uuid4())
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.users: dict[str, dict[str, object]] = {}
        self.reads = 0
        self.online = True
        self.auto_confirm = False
        self.client = httpx.Client(transport=httpx.MockTransport(self.respond))
        self.provider = Provider(self.config, self.client)

    def session(self, *, confirmed: bool = True, **claims: object) -> dict[str, object]:
        now = int(time())
        subject = str(uuid4())
        payload = dict(
            iss=self.config.issuer,
            aud="authenticated",
            exp=now + 900,
            iat=now,
            sub=subject,
            session_id=str(uuid4()),
            role="authenticated",
            is_anonymous=False,
        )
        payload.update(claims)
        token = jwt.encode(payload, self.key, algorithm="ES256", headers={"kid": self.kid})
        user = dict(
            id=payload["sub"],
            email="operator@example.invalid",
            email_confirmed_at="2026-01-01T00:00:00Z" if confirmed else None,
            aud="authenticated",
            role="authenticated",
            app_metadata={"provider": "email"},
            user_metadata={"full_name": "Test operator"},
            identities=[],
        )
        self.users[token] = user
        return dict(
            access_token=token,
            refresh_token=token_urlsafe(32),
            token_type="bearer",
            expires_in=900,
            expires_at=now + 900,
            user=user,
        )

    def respond(self, request: httpx.Request) -> httpx.Response:
        if not self.online:
            return httpx.Response(503)
        if request.url.path.endswith("/settings"):
            return httpx.Response(200, json={"mailer_autoconfirm": self.auto_confirm})
        if request.url.path.endswith("/.well-known/jwks.json"):
            self.reads += 1
            key = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(self.key.public_key()))
            return httpx.Response(
                200, json={"keys": [{**key, "alg": "ES256", "kid": self.kid, "use": "sig"}]}
            )
        user = self.users.get(request.headers.get("Authorization", "").removeprefix("Bearer "))
        if request.url.path.endswith("/user") and user:
            return httpx.Response(200, json=user)
        return httpx.Response(401)
