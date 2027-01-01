from __future__ import annotations

import re
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, Field, JsonValue, StringConstraints

from app.investigation.correlation import Group
from app.telemetry.models import Environment, Model, Name, redact

State = Literal["detected", "acknowledged", "investigating", "mitigating", "resolved", "closed"]
Level = Literal["low", "medium", "high", "critical"]
TRANSITIONS: dict[State, list[State]] = {
    "detected": ["acknowledged"],
    "acknowledged": ["investigating"],
    "investigating": ["mitigating", "resolved"],
    "mitigating": ["investigating", "resolved"],
    "resolved": ["investigating", "closed"],
    "closed": [],
}


def clean(value: str) -> str:
    value = redact(value).strip()
    if (
        not value
        or value == "[redacted]"
        or re.search(r"(?:[a-zA-Z]:[\\/]|/(?:home|Users|etc|var)/)", value)
    ):
        raise ValueError("Use a non-sensitive description")
    return value


Reason = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=4, max_length=512),
    AfterValidator(clean),
]
Title = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=3, max_length=120),
    AfterValidator(clean),
]


class Create(Model):
    request_key: UUID
    title: Title
    description: Reason
    severity: Level
    service: Name


class Transition(Model):
    kind: Literal["transition"]
    destination: State
    reason: Reason


class Assign(Model):
    kind: Literal["assignment"]
    owner: str | None = Field(max_length=36)
    reason: Reason


class Classify(Model):
    kind: Literal["severity"]
    severity: Level
    reason: Reason


class Note(Model):
    kind: Literal["note"]
    reason: Reason


class Tags(Model):
    kind: Literal["tags"]
    tags: list[Name] = Field(max_length=8)


class Action(Model):
    kind: Literal["response"]
    title: Title
    service: Name
    reason: Reason
    outcome: Literal["proposed", "operator-reported", "verified by operator"]


class Capture(Model):
    kind: Literal["snapshot"]


class Assessment(Model):
    kind: Literal["assessment"]
    snapshot: int = Field(ge=1)
    decision: Literal["accepted", "rejected", "alternative", "unknown"]
    service: Name | None = None
    reason: Reason


class Review(Model):
    kind: Literal["postmortem"]
    stage: Literal["draft", "final"]
    summary: Reason
    contributing_factors: Reason
    lessons: Reason
    follow_up: Reason


class FollowUp(Model):
    kind: Literal["follow_up"]
    title: Title
    owner: str | None = Field(max_length=36)
    reason: Reason


class Complete(Model):
    kind: Literal["completed"]
    action_revision: int = Field(ge=1)
    reason: Reason


Change = Annotated[
    Transition
    | Assign
    | Classify
    | Note
    | Tags
    | Action
    | Capture
    | Assessment
    | Review
    | FollowUp
    | Complete,
    Field(discriminator="kind"),
]


class Command(Model):
    revision: int = Field(ge=1)
    change: Change


class RecoverySample(Model):
    event_id: UUID
    service: str
    occurred_us: int
    received_at: int


class Snapshot(Model):
    start_us: int
    end_us: int
    latest_receipt: int | None
    group: Group | None
    model_version: str | None
    feature_schema: str
    algorithm: str
    health: dict[str, str]
    potential_paths: dict[str, list[str]]
    span_ids: dict[str, str]
    topology_revision: str | None = None
    healthy_samples: list[RecoverySample] = Field(default_factory=list)
    recovery: Literal["verified", "incomplete", "unavailable", "stale"]


class Incident(Model):
    id: str
    reference: str
    environment_id: Environment
    title: str
    description: str
    severity: Level
    status: State
    owner: str | None
    services: list[str]
    tags: list[str]
    created: int
    detected: int | None
    acknowledged: int | None
    resolved: int | None
    closed: int | None
    revision: int
    run_id: str | None
    source_key: str


class ResolutionCheck(Model):
    revision: int
    checked_at: float
    state: Literal["verified", "incomplete", "unavailable", "stale", "manual_required"]
    valid_until: int | None = None
    latest_receipt: int | None = None
    run_state: str | None = None
    run_version: int | None = None


class Detail(Model):
    incident: Incident
    transitions: list[State]
    latest_snapshot: Snapshot | None
    snapshot_revision: int | None
    assessment: Entry | None
    postmortem: Entry | None
    pending_actions: list[Entry]


class Entry(Model):
    revision: int
    kind: str
    actor: str
    recorded: int
    request_id: str
    payload: dict[str, JsonValue]


class Queue(Model):
    items: list[Incident]
    next_offset: int | None


class History(Model):
    items: list[Entry]
    next_after: int | None


class Filter(Model):
    search: str = Field(default="", max_length=80)
    status: State | None = None
    severity: Level | None = None
    service: Name | None = None
    owner: str | None = Field(default=None, max_length=36)
    since: int | None = Field(default=None, ge=0, le=253402300799)
    until: int | None = Field(default=None, ge=0, le=253402300799)
    sort: Literal["newest", "oldest", "severity"] = "newest"
    offset: int = Field(default=0, ge=0, le=512)
