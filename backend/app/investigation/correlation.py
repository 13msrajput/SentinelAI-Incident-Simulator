"""Evidence-only symptom grouping and candidate ranking. Scores are ordinal."""

from collections import defaultdict
from typing import Literal

from app.investigation.graph import Edge, reverse_paths
from app.telemetry.models import Model

VERSION = "dependency-evidence-v1"


class Signal(Model):
    service: str
    at: int
    event_id: str
    trace: str | None
    score: float
    threshold: float
    error_pct: float
    latency_ms: float
    saturated: bool
    log_id: str | None = None
    span_error: bool = False


class Candidate(Model):
    service: str
    score: float
    first: int
    signal: Signal
    paths: dict[str, list[str]]
    missing: list[str]
    conflict: list[str]


class Group(Model):
    key: str
    opened: int
    last: int
    recovered: int | None = None
    services: list[str]
    count: int
    candidates: list[Candidate]
    state: Literal["ranked", "uncertain", "insufficient"]


def components(hits: list[Signal], edges: set[tuple[str, str]]) -> list[list[Signal]]:
    remaining = {s.service: s for s in hits}
    groups = []
    while remaining:
        stack = [remaining.pop(min(remaining))]
        members = []
        while stack:
            item = stack.pop()
            members.append(item)
            linked = [
                name
                for name, other in remaining.items()
                if item.trace
                and item.trace == other.trace
                and (item.service, name) in edges
                and item.span_error
                and other.span_error
            ]
            stack.extend(remaining.pop(name) for name in linked)
        groups.append(members)
    return groups


def rank(hits: list[Signal], edges: list[Edge]) -> list[Candidate]:
    by_service: dict[str, list[Signal]] = defaultdict(list)
    for hit in hits:
        by_service[hit.service].append(hit)
    earliest = min(h.at for h in hits)
    result = []
    for service, rows in by_service.items():
        first = min(h.at for h in rows)
        best = max(rows, key=lambda h: (h.saturated, h.span_error, h.error_pct, h.score, -h.at))
        paths = {k: v for k, v in reverse_paths(edges, service).items() if k in by_service}
        failing_deps = sorted(
            {e.dependency for e in edges if e.caller == service and e.dependency in by_service}
        )
        coverage = len(paths) / max(1, len(by_service) - 1)
        local = min(1.0, max(0.0, (best.score - best.threshold) / max(0.01, 1 - best.threshold)))
        score = (
            3 * coverage
            + 2 * int(best.saturated)
            + int(best.span_error)
            + min(1, best.error_pct / 15)
            + local
            + 1 / (1 + (first - earliest) / 5)
            - 0.75 * bool(failing_deps)
        )
        missing = []
        if not best.log_id:
            missing.append("No associated error log")
        if not best.span_error:
            missing.append("No corroborating error span")
        result.append(
            Candidate(
                service=service,
                score=round(score, 4),
                first=first,
                signal=best,
                paths=paths,
                missing=missing,
                conflict=failing_deps,
            )
        )
    return sorted(result, key=lambda c: (-c.score, c.first, c.service))


def correlate(
    frames: dict[int, list[Signal]],
    edges: list[Edge],
    complete: set[int],
    *,
    corroborate: bool = True,
) -> list[Group]:
    adjacent = {
        (a, b) for e in edges for a, b in ((e.caller, e.dependency), (e.dependency, e.caller))
    }
    episodes: list[list[Signal]] = []
    active: dict[int, set[str]] = {}
    recovery: dict[int, int] = {}
    for at, hits in sorted(frames.items()):
        used: set[int] = set()
        prior = {h.service for h in frames.get(at - 5, [])}
        eligible = [
            h
            for h in hits
            if h.span_error
            and (not corroborate or h.error_pct >= 5)
            or h.saturated
            or h.service in prior
        ]
        for part in components(eligible, adjacent):
            services = {p.service for p in part}
            matches = [
                (len(services & members), i)
                for i, members in active.items()
                if i not in used and services & members and at - episodes[i][-1].at <= 10
            ]
            if matches:
                _, index = max(matches, key=lambda m: (m[0], -m[1]))
                episodes[index].extend(part)
                recovery.pop(index, None)
            else:
                index = len(episodes)
                episodes.append(part)
            active[index] = services
            used.add(index)
        for index in list(active):
            if (
                index not in used
                and at in complete
                and at - episodes[index][-1].at >= 10
                and not active[index].intersection(h.service for h in hits)
            ):
                recovery[index] = at
                del active[index]
            elif at - episodes[index][-1].at > 10:
                del active[index]
    groups = []
    for i, rows in enumerate(episodes):
        candidates = rank(rows, edges)
        best = candidates[0]
        state: Literal["ranked", "uncertain", "insufficient"] = "ranked"
        if not (best.signal.span_error or best.signal.log_id or best.signal.saturated):
            state = "insufficient"
        elif len(candidates) > 1 and best.score - candidates[1].score < 0.35:
            state = "uncertain"
        groups.append(
            Group(
                key=min(h.event_id for h in rows if h.at == rows[0].at),
                opened=rows[0].at,
                last=rows[-1].at,
                recovered=recovery.get(i),
                services=sorted({h.service for h in rows}),
                count=len(rows),
                candidates=candidates,
                state=state,
            )
        )
    return sorted(groups, key=lambda g: (-g.last, g.key))
