import re
from datetime import UTC, datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    FiniteFloat,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.telemetry.catalog import UNITS

Environment = Literal["commerce", "application"]
Severity = Literal["info", "warning", "error", "critical"]
TraceId = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]
SpanId = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{16}$")]
Name = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_.-]{0,47}$")]
ShortText = Annotated[str, Field(min_length=1, max_length=512)]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


def redact(value: str) -> str:
    # Discard entire messages that resemble credential material to avoid partial disclosure.
    if re.search(
        r"(?i)authorization|bearer\s|cookie|passw(?:or)?d|secret|token|api[-_ ]?key|"
        r"private key|://[^ /]+@|[\w.+-]+@[\w.-]+\.[a-z]+|eyJ[\w-]+\.",
        value,
    ):
        return "[redacted]"
    return "".join(c if c.isprintable() else " " for c in value)


class Metric(Model):
    type: Literal["metric"]
    name: Name
    value: FiniteFloat = Field(ge=0, le=1e9)
    unit: Literal["requests", "ms", "%"]

    @model_validator(mode="after")
    def valid_measurement(self) -> Self:
        if UNITS.get(self.name) != self.unit or self.unit == "%" and self.value > 100:
            raise ValueError("Unsupported measurement")
        if self.unit == "requests" and not self.value.is_integer():
            raise ValueError("Expected a count")
        return self


class Log(Model):
    type: Literal["log"]
    message: ShortText

    _clean = field_validator("message")(redact)


class Span(Model):
    type: Literal["span"]
    operation: ShortText
    duration_ms: FiniteFloat = Field(ge=0, le=300000)
    parent_span_id: SpanId | None = None
    status: Literal["ok", "error", "unset"]

    _clean = field_validator("operation")(redact)


class Notice(Model):
    type: Literal["health", "deployment", "fault", "incident"]
    message: ShortText

    _clean = field_validator("message")(redact)


class Event(Model):
    event_id: UUID
    run_id: UUID | None = None
    workspace_id: UUID
    environment_id: Environment
    service_id: Name
    occurred_at: AwareDatetime
    severity: Severity = "info"
    trace_id: TraceId | None = None
    span_id: SpanId | None = None
    correlation_id: UUID | None = None
    attributes: dict[Name, ShortText] = Field(default_factory=dict, max_length=12)
    payload: Annotated[Metric | Log | Span | Notice, Field(discriminator="type")]

    @field_validator("occurred_at")
    @classmethod
    def utc(cls, value: datetime) -> datetime:
        return value.astimezone(UTC)

    @field_validator("attributes")
    @classmethod
    def safe_attributes(cls, attrs: dict[str, str]) -> dict[str, str]:
        return {
            k: redact(v) for k, v in attrs.items() if k in {"component", "transport", "version"}
        }

    @model_validator(mode="after")
    def relationships(self) -> Self:
        if self.span_id and not self.trace_id:
            raise ValueError("Missing trace")
        if self.trace_id == "0" * 32 or self.span_id == "0" * 16:
            raise ValueError("Invalid identifier")
        if isinstance(self.payload, Span) and (
            not self.span_id or self.payload.parent_span_id in {self.span_id, "0" * 16}
        ):
            raise ValueError("Invalid span relationship")
        return self


class Batch(Model):
    events: list[Event] = Field(min_length=1, max_length=100)


class Receipt(Model):
    accepted: int
    duplicates: int


class Start(Model):
    seed: int = Field(default=42, ge=0, le=2147483647)
    pattern: Literal["steady", "burst", "diurnal"] = "steady"


class Command(Model):
    action: Literal["tick", "pause", "resume", "stop", "reset", "fault", "restore"]
    version: int = Field(ge=1)
    scenario: Name | None = None
    duration: int = Field(default=4, ge=1, le=12)


class Fault(Model):
    scenario: str
    origin: str
    affected: list[str]
    symptom: str
    severity: str
    start_step: int
    duration: int
    end_step: int | None


class Run(Model):
    id: UUID
    started: int
    seed: int
    pattern: str
    step: int
    version: int
    state: str
    fault: Fault | None


class EvaluationLabel(Fault):
    start_utc_seconds: int
    planned_duration_seconds: int
    end_utc_seconds: int | None
    recovery_behavior: str


class Manifest(Model):
    generator: Literal["commerce-v1"] = "commerce-v1"
    schema_version: Literal[1] = 1
    cadence_seconds: Literal[5] = 5
    run: Run
    labels: list[EvaluationLabel]


class SimulationCapacity(Model):
    remaining: int
    tick: int
    start: int


class SimulationUpdate(Run):
    capacity: SimulationCapacity


class Catalog(Model):
    capacity: SimulationCapacity | None = None
    services: list[str]
    scenarios: list[str]
    run: Run | None


class Filters(Model):
    run_id: UUID | None = None
    environment_id: Environment = "commerce"
    service_id: Name | None = None
    minutes: int = Field(default=15, ge=1, le=1440)


class LogFilters(Filters):
    severity: Severity | None = None
    search: str = Field(default="", max_length=64)
    trace_id: TraceId | None = None
    cursor: str | None = Field(default=None, max_length=256)


class ExportFilters(Filters):
    features_only: bool = False
    until: AwareDatetime | None = None
    cursor: str | None = Field(default=None, max_length=256)


class LogContext(Model):
    template: str
    current_count: int
    previous_count: int
    window_seconds: int
    span: Event | None
    metrics: dict[str, float]


class Page(Model):
    items: list[Event]
    next_cursor: str | None


class Point(Model):
    at: int
    service_id: str
    measures: dict[str, float]


class Overview(Model):
    items: list[Point]
    latest_us: int | None
    latest_received_at: int | None
    health: dict[str, str]
    bucket_seconds: int
