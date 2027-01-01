import json
from collections import defaultdict
from time import perf_counter_ns, time
from typing import Literal
from uuid import UUID

from sqlalchemy import Connection, text

from app.detection.artifact import Release, active
from app.detection.features import FEATURES, LOOKBACK, UNITS_OUT, Vector, extract, statistic
from app.telemetry.models import Batch, Metric, Model


class Evidence(Model):
    feature: str
    unit: str
    value: float
    low: float
    high: float


class Prediction(Model):
    event_id: UUID
    service_id: str
    at: int
    inferred_at: int
    version: str | None
    algorithm: str | None
    status: Literal["scored", "missing", "unavailable"]
    score: float | None = None
    threshold: float | None = None
    forest_score: float | None = None
    forest_threshold: float | None = None
    severity: Literal["normal", "warning", "critical"] | None = None
    evidence: list[Evidence] = []
    elapsed_us: float | None = None
    prior_samples: int = 0


class Alert(Model):
    opened: int
    last_hit: int
    recovered: int | None
    feedback: Literal["useful", "false_alarm"] | None
    services: list[str]
    hits: int


class Timeline(Model):
    items: list[Prediction]
    groups: list[Alert]
    next_before: int | None


def predict(
    release: Release | None,
    service: str,
    at: int,
    event_id: UUID,
    measures: dict[str, float],
    prior: list[Vector],
) -> Prediction:
    start = perf_counter_ns()
    result = Prediction(
        event_id=event_id,
        service_id=service,
        at=at,
        inferred_at=int(time()),
        version=release.version if release else None,
        algorithm=release.algorithm if release else None,
        prior_samples=len(prior),
        status="unavailable",
    )
    if release is None:
        return result
    x = extract(measures)
    if x is None:
        result.status = "missing"
        return result
    ref = release.references[service]
    forest = release.forest_score(x)
    score = (
        forest
        if release.algorithm == "isolation_forest"
        else statistic(release.algorithm, x, prior, ref.center, ref.scale)
    )
    result.status = "scored"
    result.score, result.threshold = score, release.threshold
    result.forest_score, result.forest_threshold = forest, release.forest_threshold
    result.severity = (
        ("critical" if x[0] >= 100 and x[1] >= 10 else "warning")
        if score >= release.threshold
        else "normal"
    )
    result.evidence = [
        Evidence(feature=name, unit=unit, value=value, low=low, high=high)
        for name, unit, value, low, high in zip(
            FEATURES, UNITS_OUT, x, ref.low, ref.high, strict=True
        )
    ]
    result.elapsed_us = (perf_counter_ns() - start) / 1000
    return result


def record(db: Connection, wid: UUID, batch: Batch) -> None:
    # Called once for a newly committed simulator interval, inside its write transaction.
    values: dict[str, dict[str, float]] = defaultdict(dict)
    anchors: dict[str, UUID] = {}
    for event in batch.events:
        if isinstance(event.payload, Metric):
            service = event.service_id
            values[service][event.payload.name] = event.payload.value
            if service not in anchors or event.payload.name == "latency_mean":
                anchors[service] = event.event_id
    if not values:
        return
    first = batch.events[0]
    at = int(first.occurred_at.timestamp())
    args = {"w": str(wid), "r": str(first.run_id), "at": at, "cut": at - LOOKBACK}
    history: dict[str, list[Vector]] = defaultdict(list)
    # Only this run's already persisted point-in-time evidence can enter the lookback.
    for (raw,) in db.execute(
        text(
            "SELECT document FROM detection_points WHERE workspace_id=:w "
            "AND run_id=:r AND at>=:cut AND at<:at ORDER BY at LIMIT 132"
        ),
        args,
    ):
        doc = json.loads(raw)
        if doc["status"] == "scored":
            history[doc["service_id"]].append(tuple(item["value"] for item in doc["evidence"]))
    release = active()
    points = [predict(release, s, at, anchors[s], m, history[s]) for s, m in values.items()]
    hits = any(p.severity in ("warning", "critical") for p in points)
    last = db.execute(
        text(
            "SELECT opened,last_hit,recovered FROM detection_groups "
            "WHERE workspace_id=:w AND run_id=:r ORDER BY opened DESC LIMIT 1"
        ),
        args,
    ).first()
    opened = None
    if hits:
        if last and at - last.last_hit <= 10:
            opened = last.opened
            db.execute(
                text(
                    "UPDATE detection_groups SET last_hit=:at,recovered=NULL "
                    "WHERE workspace_id=:w AND run_id=:r AND opened=:o"
                ),
                {**args, "o": opened},
            )
        else:
            opened = at
            db.execute(
                text(
                    "INSERT INTO detection_groups(workspace_id,run_id,opened,last_hit) "
                    "VALUES(:w,:r,:at,:at)"
                ),
                args,
            )
    elif last and last.recovered is None and all(p.status == "scored" for p in points):
        db.execute(
            text(
                "UPDATE detection_groups SET recovered=:at WHERE workspace_id=:w "
                "AND run_id=:r AND opened=:o"
            ),
            {**args, "o": last.opened},
        )
    db.execute(
        text(
            "INSERT INTO detection_points(workspace_id,event_id,run_id,service_id,at,"
            "group_opened,document) VALUES(:w,:e,:r,:s,:at,:o,:doc)"
        ),
        [
            {
                **args,
                "e": str(p.event_id),
                "s": p.service_id,
                "doc": p.model_dump_json(),
                "o": opened if p.severity in ("warning", "critical") else None,
            }
            for p in points
        ],
    )
