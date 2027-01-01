"""Numeric, causal projections shared by training and the native worker."""

import math
from collections.abc import Sequence
from typing import Literal, Self

from pydantic import Field, model_validator

from app.detection.features import FEATURES, Vector, extract
from app.telemetry.catalog import DEPENDENCIES
from app.telemetry.models import Batch, Metric, Model

SCHEMA = "commerce-window-v1"
METRICS = (*FEATURES, "pool_pct")
TARGETS = ("degradation", "pressure")
METHODS = ("persistence", "average", "seasonal")
WINDOW, STEP, HORIZON = 6, 5, 10
NAMES = tuple(
    f"{name}_{kind}"
    for name in METRICS
    for kind in ("now", "lag1", "lag4", "lag5", "mean", "sd", "per_s")
) + ("pool_present",)
type Window = Sequence[tuple[int, Vector | None]]


def observations(batch: Batch) -> dict[str, Vector | None]:
    values: dict[str, dict[str, float]] = {}
    first = batch.events[0]
    for e in batch.events:
        if isinstance(e.payload, Metric):
            row = values.setdefault(e.service_id, {})
            if (
                e.payload.name in row
                or e.occurred_at != first.occurred_at
                or e.run_id != first.run_id
                or e.workspace_id != first.workspace_id
                or e.environment_id != "commerce"
                or e.service_id not in DEPENDENCIES
            ):
                raise ValueError("Inconsistent interval")
            row[e.payload.name] = e.payload.value
    result: dict[str, Vector | None] = {}
    for service in DEPENDENCIES:
        m = values.get(service, {})
        x = extract(m)
        if service == "database":
            x = (*x, m["pool_utilization"]) if x and "pool_utilization" in m else None
        result[service] = x
    return result


def project(history: Window, at: int) -> Vector | None:
    if len(history) != WINDOW:
        return None
    rows: list[Vector] = []
    for i, (t, v) in enumerate(history):
        if (
            t != at - (WINDOW - i - 1) * STEP
            or not v
            or len(v) not in (5, 6)
            or (rows and len(rows[0]) != len(v))
            or not all(map(math.isfinite, v))
        ):
            return None
        rows.append(v)
    output: list[float] = []
    for series in zip(*rows, strict=True):
        mean = sum(series) / WINDOW
        sd = math.sqrt(sum((v - mean) ** 2 for v in series) / WINDOW)
        output.extend(
            (
                series[-1],
                series[-2],
                series[1],
                series[0],
                mean,
                sd,
                (series[-1] - series[-2]) / STEP,
            )
        )
    if len(rows[0]) == 5:
        output.extend([0.0] * 7)
    return (*output, float(len(rows[0]) == 6))


def forecast(x: Vector, metric: str, method: str, ahead: int) -> float:
    if ahead not in (STEP, HORIZON) or method not in METHODS:
        raise ValueError("Unknown horizon or method")
    # The same phase one observed 30s traffic cycle ago.
    offset = {"persistence": 0, "average": 4, "seasonal": 3 if ahead == STEP else 2}
    return x[METRICS.index(metric) * 7 + offset[method]]


def present(v: Vector, target: str) -> bool:
    return v[0] >= 100 if target == "degradation" else v[2] >= 14


def future(current: Vector, following: Sequence[Vector], target: str) -> int | None:
    """Lead in seconds, zero for no onset. Ineligible and censored windows abstain."""
    if len(following) != 2 or present(current, target):
        return None
    return next((i * STEP for i, v in enumerate(following, 1) if present(v, target)), 0)


class Risk(Model):
    algorithm: Literal["prevalence", "logistic", "tree"]
    prior: dict[str, float] = {}
    weights: Vector = ()
    intercept: float = 0
    nodes: list[tuple[int, float, int, int]] = Field(default=[], max_length=63)
    threshold: float = Field(default=1.01, gt=0, le=1.01)

    @model_validator(mode="after")
    def compatible(self) -> Self:
        if self.algorithm == "prevalence":
            if self.prior.keys() != DEPENDENCIES.keys() or any(
                not 0 <= p <= 1 for p in self.prior.values()
            ):
                raise ValueError("Invalid prior")
        elif self.algorithm == "logistic":
            if len(self.weights) != len(NAMES):
                raise ValueError("Wrong coefficients")
        else:
            if not self.nodes:
                raise ValueError("Empty tree")
            for i, (feature, value, left, right) in enumerate(self.nodes):
                if feature == -1 and 0 <= value <= 1 and left == right == -1:
                    continue
                if not (0 <= feature < len(NAMES) and i < left < right < len(self.nodes)):
                    raise ValueError("Invalid node")
        return self

    def score(self, service: str, x: Vector) -> tuple[float, list[str]]:
        if self.algorithm == "prevalence":
            return self.prior[service], ["Service training frequency only. No live predictors."]
        if self.algorithm == "logistic":
            effects = [w * v for w, v in zip(self.weights, x, strict=True)]
            order = sorted(range(len(x)), key=lambda i: -abs(effects[i]))
            z = max(-50.0, min(50.0, self.intercept + sum(effects)))
            return 1 / (1 + math.exp(-z)), [
                f"{NAMES[i]} {x[i]:.2f} ({effects[i]:+.2f} log odds)" for i in order[:3]
            ]
        path = []
        node = self.nodes[0]
        while node[0] >= 0:
            i, cut, left, right = node
            low = x[i] <= cut
            op = "≤" if low else ">"
            path.append(f"{NAMES[i]} {x[i]:.2f} {op} {cut:.2f}")
            node = self.nodes[left if low else right]
        return node[1], path


def warning(score: float, threshold: float) -> str:
    if score < threshold:
        return "normal"
    return "high" if score >= 0.65 else "elevated"


def should_open(at: int, last: int | None) -> bool:
    return last is None or at - last > 15


class Reference(Model):
    cuts: Vector
    fractions: Vector
    count: int = Field(gt=0)


class Bundle(Model):
    schema_id: Literal["commerce-window-v1"]
    features: tuple[str, ...]
    horizon: Literal[10]
    version: str
    dataset_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    risks: dict[str, Risk]
    methods: dict[str, dict[str, str]]
    references: dict[str, dict[str, Reference]]

    @model_validator(mode="after")
    def compatible(self) -> Self:
        if (
            self.features != NAMES
            or set(self.risks) != set(TARGETS)
            or set(self.methods) != {"5", "10"}
            or self.references.keys() != DEPENDENCIES.keys()
        ):
            raise ValueError("Incompatible projection")
        for choices in self.methods.values():
            if set(choices) != set(METRICS) or set(choices.values()) - set(METHODS):
                raise ValueError("Unknown forecast")
        for service, refs in self.references.items():
            names = METRICS if service == "database" else METRICS[:-1]
            if set(refs) != set((*names, *TARGETS)):
                raise ValueError("Incomplete reference")
            for ref in refs.values():
                if not (
                    1 <= len(ref.cuts) == len(ref.fractions) <= 10
                    and all(0 <= f <= 1 for f in ref.fractions)
                ):
                    raise ValueError("Invalid CDF")
        return self
