import csv
import io
from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID, uuid5

from fastapi import HTTPException
from pydantic import Field, ValidationError

from app.telemetry.models import Batch, Event, Model, Name, ShortText, SpanId, TraceId


class ImportFile(Model):
    format: Literal["csv", "json"]
    content: str = Field(min_length=1, max_length=250000)


def parse_file(file: ImportFile) -> Batch:
    try:
        if file.format == "json":
            return Batch.model_validate_json(file.content)
        reader = csv.DictReader(io.StringIO(file.content, newline=""), strict=True)
        if reader.fieldnames != ["event_json"]:
            raise ValueError
        events: list[Event] = []
        for row in reader:
            if len(events) == 100 or len(row) != 1:
                raise ValueError
            events.append(Event.model_validate_json(row["event_json"]))
        return Batch(events=events)
    except (ValueError, TypeError, csv.Error, RecursionError):
        raise HTTPException(422) from None


class WireStatus(Model):
    code: Literal[0, 1, 2] = 0


class WireSpan(Model):
    status: WireStatus | None = None
    traceId: TraceId
    spanId: SpanId
    parentSpanId: SpanId | None = None
    name: ShortText
    startTimeUnixNano: Annotated[str, Field(pattern=r"^[0-9]{1,19}$")]
    endTimeUnixNano: Annotated[str, Field(pattern=r"^[0-9]{1,19}$")]


class SpanAdapter(Model):
    service_name: Name
    spans: list[WireSpan] = Field(min_length=1, max_length=100)


def adapt(wid: UUID, data: SpanAdapter) -> Batch:
    events: list[Event] = []
    for s in data.spans:
        start = int(s.startTimeUnixNano)
        try:
            events.append(
                Event.model_validate(
                    dict(
                        workspace_id=wid,
                        environment_id="application",
                        service_id=data.service_name,
                        event_id=uuid5(wid, "span/" + s.traceId + "/" + s.spanId),
                        occurred_at=datetime.fromtimestamp(start // 1000 / 1e6, UTC),
                        trace_id=s.traceId,
                        span_id=s.spanId,
                        payload=dict(
                            type="span",
                            operation=s.name,
                            parent_span_id=s.parentSpanId,
                            duration_ms=(int(s.endTimeUnixNano) - start) / 1e6,
                            status=("unset", "ok", "error")[s.status.code if s.status else 0],
                        ),
                    )
                )
            )
        except ValidationError:
            raise HTTPException(422) from None
    return Batch(events=events)
