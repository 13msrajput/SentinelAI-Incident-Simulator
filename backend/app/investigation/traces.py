"""Timing projections for synchronous traces. Never infer a wait from nesting alone."""

from collections import defaultdict
from typing import Literal

from app.telemetry.models import Event, Model, Span


class TimedSpan(Model):
    event_id: str
    id: str
    parent: str | None
    service: str
    operation: str
    status: str
    attributes: dict[str, str]
    correlation: str | None
    start_us: int
    duration_us: int
    depth: int = 0
    self_us: int | None = None
    contribution_us: int | None = None


class Trace(Model):
    trace_id: str
    start_us: int
    duration_us: int
    state: Literal["partial", "timing estimate"]
    issues: list[str]
    spans: list[TimedSpan]
    logs: list[Event]
    log_limit_reached: bool
    anomalies: list[str]


def analyze_trace(
    trace_id: str, events: list[Event], logs: list[Event], anomalies: list[str]
) -> Trace:
    spans = [
        TimedSpan(
            event_id=str(e.event_id),
            id=e.span_id,
            parent=e.payload.parent_span_id,
            service=e.service_id,
            operation=e.payload.operation,
            status=e.payload.status,
            attributes=e.attributes,
            correlation=str(e.correlation_id) if e.correlation_id else None,
            start_us=round(e.occurred_at.timestamp() * 1e6),
            duration_us=round(e.payload.duration_ms * 1000),
        )
        for e in events
        if isinstance(e.payload, Span) and e.span_id
    ]
    if not 1 <= len(spans) <= 256:
        raise ValueError("Expected one to 256 spans")
    spans.sort(key=lambda s: (s.start_us, s.id))
    by_id = {s.id: s for s in spans}
    issues = set()
    if len(by_id) != len(spans):
        issues.add("Duplicate span identity")
    if sum(s.parent is None for s in spans) != 1:
        issues.add("Expected one observed root")
    children: dict[str, list[TimedSpan]] = defaultdict(list)
    for s in spans:
        if s.parent:
            children[s.parent].append(s)
        parent = by_id.get(s.parent or "")
        if s.parent and parent is None:
            issues.add("Missing parent")
        if parent and (s.start_us < parent.start_us or end(s) > end(parent)):
            issues.add("Child outside parent interval")
        seen = {s.id}
        while parent:
            if parent.id in seen:
                issues.add("Parent cycle")
                break
            seen.add(parent.id)
            parent = by_id.get(parent.parent or "")
        s.depth = len(seen) - 1
    start = min(s.start_us for s in spans)
    finish = max(end(s) for s in spans)
    if not issues:
        # Partition at every boundary. On overlap, the latest-finishing active child
        # is the estimated blocking branch. Each wall-clock interval gets one owner.
        root = next(s for s in spans if s.parent is None)
        boundaries = sorted({n for s in spans for n in (s.start_us, end(s))})
        for s in spans:
            intervals = sorted((c.start_us, end(c)) for c in children[s.id])
            covered, cursor = 0, s.start_us
            for a, b in intervals:
                covered += max(0, b - max(a, cursor))
                cursor = max(cursor, b)
            s.self_us = s.duration_us - covered
            s.contribution_us = 0
        for a, b in zip(boundaries, boundaries[1:], strict=False):
            node = root
            while True:
                live = [c for c in children[node.id] if c.start_us <= a and end(c) >= b]
                if not live:
                    break
                node = min(live, key=lambda c: (-end(c), c.id))
            node.contribution_us = (node.contribution_us or 0) + b - a
    # Display subtrees together; the independent time axis preserves concurrent starts.
    ordered = []
    visited: set[str] = set()
    for head in [s for s in spans if s.parent not in by_id] + spans:
        stack = [head]
        while stack:
            item = stack.pop()
            if item.event_id in visited:
                continue
            visited.add(item.event_id)
            ordered.append(item)
            stack.extend(reversed(children[item.id]))
    return Trace(
        trace_id=trace_id,
        start_us=start,
        duration_us=finish - start,
        state="partial" if issues else "timing estimate",
        issues=sorted(issues),
        spans=ordered,
        logs=logs[:40],
        log_limit_reached=len(logs) > 40,
        anomalies=anomalies,
    )


def end(span: TimedSpan) -> int:
    return span.start_us + span.duration_us
