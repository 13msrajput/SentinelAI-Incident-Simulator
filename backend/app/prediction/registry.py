"""Code-reviewed local releases. Users can change only their own workspace pointer."""

from hashlib import sha256
from pathlib import Path
from time import time
from typing import Literal
from uuid import UUID, uuid4

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from app.config import ROOT
from app.identity.access import Access
from app.prediction.core import SCHEMA, Bundle
from app.telemetry.models import Model

PIN = ROOT / "docs/ml/evidence/outlook/evaluation.json"
PIN_HASH = "96e6ddccf0154ac2c7e5b0d0c8d556bd7b8ecf24c4ed83935acae0c8e2efc6fb"
DIRECTORY = ROOT / "ml/artifacts"
DEFAULT = "outlook-1"
CANDIDATE = "outlook-2"
type Operation = Literal["validate", "promote", "rollback"]


class Result(BaseModel):
    algorithm: str
    threshold: float
    precision: float
    recall: float
    f1: float
    fpr: float
    brier: float
    ece: float
    average_precision: float
    roc_auc: float
    false_alerts_per_service_hour: float
    matrix: list[list[int]]
    leads: dict[str, int]
    bins: list[dict[str, float]]


class Card(BaseModel):
    version: str
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    bytes: int
    risks: dict[str, Result]
    status: str = "candidate"
    verified: bool = False


class Error(BaseModel):
    mae: float
    rmse: float


class Ledger(BaseModel):
    dataset: str
    dataset_sha256: str
    trained: str
    releases: list[Card]
    methods: dict[str, dict[str, str]]
    forecasts: dict[str, dict[str, dict[str, Error]]]
    comparison: dict[str, dict[str, Result]]
    config: dict[str, dict[str, int | float | str] | str]
    schema_id: str = SCHEMA
    name: str = "Commerce outlook"
    horizon: int = 10
    limitations: str = "Simulated only. Sudden latency failures had no reliable early signal."


class Decision(Model):
    revision: int
    id: UUID
    created: int
    action: Operation
    version: str
    digest: str
    active: str


class Registry(Model):
    ledger: Ledger | None
    active: str
    revision: int
    history: list[Decision]
    can_manage: bool


class Change(Model):
    revision: int = Field(ge=0, le=255, strict=True)
    action: Operation
    version: Literal["outlook-1", "outlook-2"]


def ledger() -> Ledger | None:
    try:
        with PIN.open("rb") as f:
            raw = f.read(100001).replace(b"\r\n", b"\n")
        if sha256(raw).hexdigest() == PIN_HASH:
            return Ledger.model_validate_json(raw)
    except (OSError, ValueError):
        pass
    return None


def checked(path: Path, card: Card, dataset: str) -> Bundle:
    with path.open("rb") as f:
        raw = f.read(65537)
    if len(raw) > 65536 or len(raw) != card.bytes or sha256(raw).hexdigest() != card.sha256:
        raise ValueError("Invalid artifact")
    bundle = Bundle.model_validate_json(raw)
    if bundle.version != card.version or bundle.dataset_sha256 != dataset:
        raise ValueError("Incompatible release")
    return bundle


def load(version: str, book: Ledger | None = None) -> Bundle | None:
    book = book or ledger()
    if book:
        for card in book.releases:
            if card.version == version:
                try:
                    return checked(DIRECTORY / (card.sha256 + ".json"), card, book.dataset_sha256)
                except (ValueError, OSError):
                    return None
    return None


def current(db: Connection, wid: UUID) -> str:
    return str(
        db.scalar(
            text(
                "SELECT active FROM model_decisions WHERE workspace_id=:w "
                "ORDER BY revision DESC LIMIT 1"
            ),
            {"w": str(wid)},
        )
        or DEFAULT
    )


def registry(access: Access, wid: UUID, before: int = 257) -> Registry:
    role = access.workspace(wid).role
    rows = [
        Decision.model_validate(r)
        for r in access.db.execute(
            text(
                "SELECT revision,id,created,action,version,digest,active FROM model_decisions "
                "WHERE workspace_id=:w ORDER BY revision DESC LIMIT 256"
            ),
            {"w": str(wid)},
        ).mappings()
    ]
    active = rows[0].active if rows else DEFAULT
    book = ledger()
    if book:
        for card in book.releases:
            card.verified = load(card.version, book) is not None
            if active == card.version:
                card.status = "active"
            elif card.version == DEFAULT or any(r.active == card.version for r in rows):
                card.status = "retired"
            elif any(r.version == card.version and r.digest == card.sha256 for r in rows):
                card.status = "validated"
    return Registry(
        ledger=book,
        active=active,
        revision=rows[0].revision if rows else 0,
        history=[r for r in rows if r.revision < before][:12],
        can_manage=role == "owner",
    )


def decide(access: Access, wid: UUID, change: Change) -> Registry:
    if access.workspace(wid).role != "owner":
        raise HTTPException(403)
    state = registry(access, wid)
    if state.revision != change.revision:
        raise HTTPException(412)
    if not state.ledger:
        raise HTTPException(503)
    target = next((c for c in state.ledger.releases if c.version == change.version), None)
    if not target or not target.verified:
        raise HTTPException(409)
    allowed = {
        "validate": {"candidate"},
        "promote": {"validated", "retired"},
        "rollback": {"retired"},
    }
    if (
        target.status not in allowed[change.action]
        or (change.action == "rollback" and target.version != DEFAULT)
        or (change.action == "promote" and target.version != CANDIDATE)
    ):
        raise HTTPException(409)
    uid = uuid4()
    try:
        access.db.execute(
            text(
                "INSERT INTO model_decisions "
                "(workspace_id,revision,id,created,action,version,digest,active) "
                "VALUES (:w,:rev,:id,:at,:action,:v,:digest,:active)"
            ),
            dict(
                w=str(wid),
                rev=state.revision + 1,
                id=str(uid),
                at=int(time()),
                action=change.action,
                v=target.version,
                digest=target.sha256,
                active=state.active if change.action == "validate" else target.version,
            ),
        )
    except IntegrityError:
        raise HTTPException(412) from None
    access.event("model." + change.action, wid, uid)
    return registry(access, wid)
