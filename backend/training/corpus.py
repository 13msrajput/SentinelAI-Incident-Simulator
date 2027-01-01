"""Frozen, independent commerce-v1 runs. All perturbations are dataset-only fixtures."""

import hashlib
import json
import os
import random
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import NAMESPACE_URL, uuid5

from app.detection.features import FEATURES, LOOKBACK, SCHEMA, Vector, extract
from app.telemetry.catalog import SCENARIOS
from app.telemetry.models import Metric, Run
from app.telemetry.simulator import generate, truth

DATASET = "commerce-challenges-v1"
STEPS = 34
FAULTS = [*SCENARIOS, None]
BASE_TIME = 1704067200


@dataclass(frozen=True)
class Group:
    index: int
    seed: int
    start: int
    partition: str
    pattern: str
    scenario: str | None
    onset: int
    duration: int
    intensity: float
    missing: bool


def groups() -> list[Group]:
    return [
        Group(
            i,
            5011 + 97 * i,
            BASE_TIME + i * 600,
            "train" if i < 48 else "validation" if i < 64 else "test",
            ("steady", "burst", "diurnal")[i % 3],
            FAULTS[i % 16],
            13 + i % 4,
            4 + i % 8,
            (0.32, 0.6, 1.0)[(i // 3) % 3],
            i % 4 == 0,
        )
        for i in range(80)
    ]


def validate_groups(items: list[Group]) -> None:
    if len({g.seed for g in items}) != len(items) or len({g.index for g in items}) != len(items):
        raise ValueError("Repeated group or seed")
    last, rank = 0, -1
    for g in items:
        partition = ("train", "validation", "test").index(g.partition)
        if partition < rank or g.start <= last + LOOKBACK:
            raise ValueError("Partition order or overlapping time window")
        last, rank = g.start + (STEPS - 1) * 5, partition


@dataclass(frozen=True)
class Sample:
    group: int
    service: str
    at: int
    x: Vector | None
    positive: bool
    history: tuple[Vector, ...]


def records(g: Group):
    wid = uuid5(NAMESPACE_URL, f"{DATASET}/workspace/{g.index}")
    run = Run(
        id=uuid5(wid, "run"),
        started=g.start,
        seed=g.seed,
        pattern=g.pattern,
        step=0,
        version=1,
        state="running",
        fault=None,
    )
    fault = (
        truth(dict(scenario=g.scenario, start_step=g.onset, duration=g.duration, end_step=None))
        if g.scenario
        else None
    )
    for step in range(STEPS):
        run.step = step
        run.fault = fault if g.onset <= step < g.onset + g.duration else None
        original = generate(wid, run)
        measures: dict[str, dict[str, float]] = {}
        for event in original.events:
            if isinstance(event.payload, Metric):
                bucket = measures.setdefault(event.service_id, {})
                if event.payload.name in bucket:
                    raise ValueError("Duplicate observation")
                bucket[event.payload.name] = event.payload.value
        for service, m in measures.items():
            rng = random.Random(f"{g.seed}/{service}/{step}/challenge")
            affected = bool(run.fault and service in run.fault.affected)
            # Attenuate native fault signatures, including a gradual onset in one run family.
            if affected:
                strength = g.intensity
                if g.index % 3 == 0:
                    strength *= min(1, (step - g.onset + 1) / 4)
                m["latency_mean"] = round(15 + strength * (m["latency_mean"] - 15), 2)
                m["error_count"] = round(m["error_count"] * strength)
                for k, baseline in (
                    ("cpu_utilization", 32),
                    ("memory_utilization", 42),
                    ("pool_utilization", 47),
                ):
                    if m.get(k, 0) > 90:
                        m[k] = round(baseline + strength * (m[k] - baseline), 2)
            # An independent transient jitter process applies regardless of label.
            if rng.random() < 0.017:
                m["latency_mean"] += round(rng.uniform(20, 90), 2)
            if g.missing and rng.random() < 0.09:
                del m[rng.choice(sorted(m))]
            yield service, g.start + step * 5, m, affected


def canonical(data: object) -> bytes:
    return (
        json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n"
    ).encode()


def prepare(folder: Path):
    folder.mkdir(parents=True, exist_ok=True)
    # Parallel deterministic replays stage complete files before publishing the manifest.
    with TemporaryDirectory(dir=folder) as temporary:
        staged = Path(temporary)
        samples, manifest = build(staged)
        for name in ("metrics.jsonl", "truth.jsonl", "manifest.json"):
            os.replace(staged / name, folder / name)
    return samples, manifest


def build(folder: Path):
    items = groups()
    validate_groups(items)
    counts: Counter[str] = Counter()
    samples: list[Sample] = []
    missing: Counter[str] = Counter()
    with (
        (folder / "metrics.jsonl").open("wb") as obs,
        (folder / "truth.jsonl").open("wb") as truthfile,
    ):
        for g in items:
            histories: dict[str, list[tuple[int, Vector]]] = {}
            for service, at, values, positive in records(g):
                key = [g.index, service, at]
                obs.write(canonical([key, values]))
                truthfile.write(canonical([key, positive]))
                x = extract(values)
                history = histories.setdefault(service, [])
                history[:] = [(t, v) for t, v in history if 0 < at - t <= LOOKBACK]
                samples.append(
                    Sample(g.index, service, at, x, positive, tuple(v for _, v in history))
                )
                counts[g.partition] += 1
                counts["metric_values"] += len(values)
                if x is not None:
                    history.append((at, x))
                else:
                    missing[g.partition] += 1
    digests = {
        p: hashlib.sha256((folder / p).read_bytes()).hexdigest()
        for p in ("metrics.jsonl", "truth.jsonl")
    }
    manifest = dict(
        dataset=DATASET,
        version=1,
        schema=SCHEMA,
        features=FEATURES,
        simulator="commerce-v1",
        procedure="backend/training/corpus.py:records",
        interval_seconds=5,
        steps=STEPS,
        groups=[asdict(g) for g in items],
        source="Project simulator with deterministic offline challenges",
        label="Origin and transitive callers during [onset,onset+duration)",
        generated=datetime.now(UTC).isoformat(),
        counts=dict(counts),
        missing=dict(missing),
        checksums=digests,
        dataset_sha256=hashlib.sha256(canonical(digests)).hexdigest(),
        limitations="Synthetic shared fault signatures; five-second interval means.",
    )
    (folder / "manifest.json").write_bytes(canonical(manifest))
    return samples, manifest
