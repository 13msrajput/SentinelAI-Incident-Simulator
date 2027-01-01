"""Wire and durable contracts. The browser never supplies simulator arguments."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field

from app.incidents.models import Reason
from app.telemetry.models import Model

State = Literal[
    "proposed",
    "awaiting_approval",
    "approved",
    "rejected",
    "cancelled",
    "expired",
    "executing",
    "verifying",
    "succeeded",
    "failed",
]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
POLICY = "commerce-restore-v1"
WINDOWS = 3
REVIEW_SECONDS = 90
APPROVAL_SECONDS = 45
VERIFY_SECONDS = 120


class Sample(Model):
    at: int
    received: int
    service: str
    latency_ms: float
    errors_pct: float
    requests_s: float
    cpu_pct: float
    memory_pct: float
    pool_pct: float | None
    health: str
    score: float
    threshold: float
    sources: dict[str, str]


class Proposal(Model):
    policy: str = POLICY
    workspace: str
    incident: str
    reference: str
    incident_revision: int
    run: str
    run_version: int
    step: int
    action: Literal["commerce.restore"] = "commerce.restore"
    target: Literal["database", "checkout", "product", "gateway"]
    hypothesis: str
    guide: str
    excerpt: str
    topology: str
    snapshot: int
    symptom: str
    log_id: str
    span_id: str
    detector: str
    trace: str
    path: list[str]
    affected: list[str]
    before: Sample
    risk: str = "Moderate · ends the current simulated disturbance early."
    effect: str = "Restore the seeded traffic profile and collect the next interval."
    uncertainty: str = "A matching symptom supports a hypothesis. Other causes remain possible."
    rollback: str = "Unavailable. A new fault cannot restore the interrupted interval."
    verification: str = (
        "Three fresh 5 s intervals. All implicated services must be healthy and below the "
        "anomaly threshold, with latency under 100 ms, errors under 5%, positive demand "
        "and CPU, memory and database pool below 80%. Check incident recovery separately."
    )


class Policy(Model):
    policy: str = POLICY
    decision: Literal["deny", "review", "permit"]
    reason: str
    approval: str
    preconditions: list[str]
    can_request: bool = False
    can_decide: bool = False
    can_cancel: bool = False
    can_release: bool = False


class Outcome(Model):
    status: Literal["pending", "verified", "partial", "not_verified", "unavailable"]
    reason: str
    samples: list[Sample] = []
    failed_services: list[str] = []
    health_sources: dict[str, list[str]] = {}
    count: int = 0


class Facts(Model):
    decision: Policy | None = None
    attempt: UUID | None = None
    duration_ms: float | None = None
    effect_version: int | None = None
    failure: str | None = None
    verification: Outcome | None = None


class Event(Model):
    revision: int
    state: State
    actor: str
    recorded_us: int
    reason: str
    request_id: str
    digest: str
    facts: Facts


class Record(Model):
    id: UUID
    proposal: Proposal
    digest: str
    state: State
    revision: int
    expires: int
    history: list[Event]


class Briefing(Model):
    id: UUID
    revision: int
    snapshot: int
    citation: str
    mode: str


class Preview(Model):
    briefing: Briefing | None = None
    checked: int
    review_seconds: int = REVIEW_SECONDS
    approval_seconds: int = APPROVAL_SECONDS
    run_version: int | None
    run_state: str | None
    policy: Policy
    recommendation: Proposal | None
    digest: str | None
    records: list[Record]
    verification: Outcome | None = None


class Request(Model):
    request_key: UUID
    digest: Digest
    action: Literal["commerce.restore"]


class Decision(Model):
    request_key: UUID
    digest: Digest
    revision: int = Field(strict=True, ge=1, le=10)
    operation: Literal["approve", "reject", "cancel", "release", "verify"]
    reason: Reason
