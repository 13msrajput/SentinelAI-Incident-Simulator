"""Point-in-time commerce observations. The feature boundary accepts numeric metrics only."""

import math
from collections.abc import Mapping, Sequence
from statistics import mean, median, pstdev
from typing import Literal

from app.telemetry.catalog import UNITS

SCHEMA = "commerce-interval-v1"
FEATURES = ("latency_ms", "error_pct", "requests_per_second", "cpu_pct", "memory_pct")
UNITS_OUT = ("ms", "%", "req/s", "%", "%")
Vector = tuple[float, ...]
Algorithm = Literal["static", "rolling_z", "mad", "ewma", "isolation_forest"]
STATISTICS: tuple[Algorithm, ...] = ("static", "rolling_z", "mad", "ewma")
LOOKBACK = 60


def extract(metrics: Mapping[str, float]) -> Vector | None:
    if metrics.keys() - UNITS.keys():
        raise ValueError("Unexpected input metric")
    if any(
        not math.isfinite(x) or x < 0 or x > (100 if UNITS[k] == "%" else 1e9)
        for k, x in metrics.items()
    ):
        return None
    if not (UNITS.keys() - {"pool_utilization"}) <= metrics.keys():
        return None
    count, errors = metrics["request_count"], metrics["error_count"]
    if not count or errors > count or int(count) != count or int(errors) != errors:
        return None
    return (
        metrics["latency_mean"],
        100 * errors / count,
        count / 5,
        metrics["cpu_utilization"],
        metrics["memory_utilization"],
    )


def statistic(
    method: Algorithm, x: Vector, prior: Sequence[Vector], center: Vector, scale: Vector
) -> float:
    """Largest upward deviation. Historical scale floors come from healthy training runs."""
    if method == "static" or len(prior) < 3:
        return max((v - m) / s for v, m, s in zip(x, center, scale, strict=True))
    scores: list[float] = []
    for i, series in enumerate(zip(*prior, strict=True)):
        floor = scale[i] / 4
        if method == "rolling_z":
            location, spread = mean(series), max(floor, pstdev(series))
        elif method == "mad":
            location = median(series)
            spread = max(floor, 1.4826 * median(abs(v - location) for v in series))
        elif method == "ewma":
            location, spread = center[i], scale[i]
            for value in series:
                location += 0.3 * (value - location)
        else:
            raise ValueError("Unknown statistical detector")
        scores.append((x[i] - location) / spread)
    return max(scores)
