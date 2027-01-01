"""Chronological, independent native runs. No modifications to generated observations."""

import random
from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from app.detection.features import Vector
from app.prediction.core import HORIZON, STEP, WINDOW, future, observations, project
from app.telemetry.catalog import DEPENDENCIES, SCENARIOS
from app.telemetry.models import Run
from app.telemetry.simulator import generate, truth
from training.corpus import canonical

DATASET = "commerce-outlook-v2"
STEPS = 48
SPLITS = ("train", "validation", "test")


@dataclass(frozen=True)
class Group:
    id: int
    seed: int
    start: int
    split: str
    pattern: str
    scenario: str | None
    onset: int
    duration: int


def groups() -> list[Group]:
    result = []
    for i in range(80):
        rng = random.Random(191034 + i)
        result.append(
            Group(
                i,
                192001 + 67 * i,
                1769904000 + i * 360,
                SPLITS[min(2, max(0, i // 16 - 2))],
                ("steady", "burst", "diurnal")[i % 3],
                [*SCENARIOS, None][i % 16],
                rng.randrange(10, 38),
                rng.randrange(3, 10),
            )
        )
    return result


def validate(items: list[Group]) -> None:
    if len({g.seed for g in items}) != len(items) or len({g.id for g in items}) != len(items):
        raise ValueError("Repeated run")
    for a, b in zip(items, items[1:], strict=False):
        if b.start - a.start <= (STEPS + WINDOW) * STEP + HORIZON or SPLITS.index(
            b.split
        ) < SPLITS.index(a.split):
            raise ValueError("Overlapping runs or partition reversal")


@dataclass(frozen=True)
class Example:
    run: int
    service: str
    at: int
    x: Vector
    now: Vector
    following: tuple[Vector, Vector]
    category: str

    def lead(self, target: str) -> int | None:
        return future(self.now, self.following, target)


def build(items: list[Group], folder: Path) -> tuple[list[Example], dict[str, object]]:
    validate(items)
    if len({g.split for g in items}) != 1:
        raise ValueError("Generate a single partition")
    examples = []
    path = folder / (items[0].split + ".jsonl")
    with path.open("wb") as output:
        for g in items:
            wid = uuid5(NAMESPACE_URL, f"{DATASET}/{g.id}")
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
                truth(
                    dict(
                        scenario=g.scenario, start_step=g.onset, duration=g.duration, end_step=None
                    )
                )
                if g.scenario
                else None
            )
            streams: dict[str, list[tuple[int, Vector]]] = {s: [] for s in DEPENDENCIES}
            for i in range(STEPS):
                run.step = i
                run.fault = fault if g.onset <= i < g.onset + g.duration else None
                at = g.start + STEP * i
                for service, v in observations(generate(wid, run)).items():
                    if v is None:
                        raise ValueError("Incomplete native interval")
                    streams[service].append((at, v))
                    output.write(canonical([g.id, service, at, v]))
            for service, rows in streams.items():
                for i in range(WINDOW - 1, STEPS - 2):
                    at, now = rows[i]
                    x = project(rows[i - WINDOW + 1 : i + 1], at)
                    if x is None:
                        raise ValueError("Non-causal window")
                    examples.append(
                        Example(
                            g.id,
                            service,
                            at,
                            x,
                            now,
                            (rows[i + 1][1], rows[i + 2][1]),
                            g.scenario or "healthy",
                        )
                    )
    return examples, dict(
        groups=[asdict(g) for g in items],
        examples=len(examples),
        sha256=sha256(path.read_bytes()).hexdigest(),
    )
