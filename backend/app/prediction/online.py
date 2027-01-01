"""Persist forecasts once at ingest. Repeated reads cannot open a new warning."""

from collections import defaultdict
from statistics import mean
from time import perf_counter_ns, time
from typing import Literal
from uuid import UUID

from sqlalchemy import Connection, text

from app.detection.features import Vector
from app.prediction.core import (
    METRICS,
    STEP,
    TARGETS,
    Bundle,
    Reference,
    forecast,
    future,
    observations,
    present,
    project,
    should_open,
    warning,
)
from app.prediction.registry import Ledger, current, load
from app.telemetry.models import Batch, Model

MINIMUM = 20
type Verdict = Literal["useful", "false_alarm"]


class Estimate(Model):
    state: str
    score: float | None = None
    threshold: float | None = None
    reasons: list[str] = []
    opened: int | None = None


class Point(Model):
    at: int
    received: int
    version: str
    observed: Vector | None
    status: str
    forecasts: dict[int, Vector] = {}
    risks: dict[str, Estimate] = {}
    elapsed_us: float = 0
    feedback: Verdict | None = None


def predict(
    bundle: Bundle | None,
    version: str,
    service: str,
    at: int,
    now: Vector | None,
    prior: list[Point],
) -> Point:
    start = perf_counter_ns()
    result = Point(
        at=at,
        received=int(time()),
        version=version,
        observed=now,
        status="unavailable" if not bundle else "insufficient",
    )
    history = [(p.at, p.observed) for p in prior[-5:]] + [(at, now)]
    x = project(history, at)
    if bundle and x and now:
        result.status = "scored"
        result.forecasts = {
            at + int(ahead): tuple(
                forecast(x, k, methods[k], int(ahead)) for k in METRICS[: len(now)]
            )
            for ahead, methods in bundle.methods.items()
        }
        for target, m in bundle.risks.items():
            if present(now, target):
                result.risks[target] = Estimate(state="observed")
                continue
            score, reasons = m.score(service, x)
            level = warning(score, m.threshold)
            estimate = Estimate(
                state=level,
                score=score,
                reasons=reasons,
                threshold=m.threshold if m.threshold <= 1 else None,
            )
            if level != "normal":
                last = next(
                    (
                        p
                        for p in reversed(prior)
                        if p.version == version
                        and target in p.risks
                        and p.risks[target].opened is not None
                    ),
                    None,
                )
                estimate.opened = (
                    at if last is None or should_open(at, last.at) else last.risks[target].opened
                )
            result.risks[target] = estimate
    result.elapsed_us = (perf_counter_ns() - start) / 1000
    return result


def capture(db: Connection, wid: UUID, batch: Batch) -> None:
    first = batch.events[0]
    at = int(first.occurred_at.timestamp())
    args = dict(w=str(wid), r=str(first.run_id), at=at, cut=at - 25)
    prior: dict[str, list[Point]] = defaultdict(list)
    for service, raw in db.execute(
        text(
            "SELECT service_id,document FROM prediction_points "
            "WHERE workspace_id=:w AND run_id=:r AND at BETWEEN :cut AND :at "
            "ORDER BY at LIMIT 55"
        ),
        args,
    ):
        prior[service].append(Point.model_validate_json(raw))
    version = current(db, wid)
    bundle = load(version)
    db.execute(
        text(
            "INSERT INTO prediction_points(workspace_id,run_id,service_id,at,document) "
            "VALUES (:w,:r,:s,:at,:doc)"
        ),
        [
            {**args, "s": s, "doc": predict(bundle, version, s, at, v, prior[s]).model_dump_json()}
            for s, v in observations(batch).items()
        ],
    )


class Shift(Model):
    kind: str
    name: str
    count: int
    reference_count: int
    value: float | None = None
    baseline: float | None = None
    warning: bool = False


def shift(values: list[float], ref: Reference, name: str) -> Shift:
    d = Shift(
        kind="prediction" if name in TARGETS else "feature",
        name=name,
        count=len(values),
        reference_count=ref.count,
    )
    if len(values) >= MINIMUM:
        d.value = max(
            abs(sum(x <= cut for x in values) / len(values) - rate)
            for cut, rate in zip(ref.cuts, ref.fractions, strict=True)
        )
        d.warning = d.value >= 0.30
    return d


def drift(points: list[Point], service: str, bundle: Bundle, book: Ledger) -> list[Shift]:
    refs = bundle.references[service]
    card = next(c for c in book.releases if c.version == bundle.version)
    rows = [p for p in points[-60:] if p.version == bundle.version]
    output = []
    for i, name in enumerate(METRICS):
        if name in refs:
            output.append(shift([p.observed[i] for p in rows if p.observed], refs[name], name))
    for target in TARGETS:
        scores = []
        errors = []
        for i, p in enumerate(rows):
            estimate = p.risks.get(target)
            if not estimate or estimate.score is None or p.observed is None:
                continue
            scores.append(estimate.score)
            if i + 2 < len(rows) and rows[i + 2].at == p.at + 2 * STEP:
                following = [r.observed for r in rows[i + 1 : i + 3] if r.observed]
                lead = future(p.observed, following, target)
                if lead is not None:
                    errors.append((estimate.score - int(lead > 0)) ** 2)
        output.append(shift(scores, refs[target], target))
        metric = card.risks[target]
        current_loss = mean(errors) if len(errors) >= MINIMUM else None
        output.append(
            Shift(
                kind="Brier",
                name=target,
                count=len(errors),
                reference_count=sum(map(sum, metric.matrix)),
                baseline=metric.brier,
                value=current_loss,
                warning=current_loss is not None and current_loss > metric.brier + 0.05,
            )
        )
    return output
