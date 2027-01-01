"""Data-only release format. Training dependencies never run inside the API worker."""

import math
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from struct import pack, unpack
from typing import Literal, Self

from pydantic import Field, model_validator

from app.detection.features import FEATURES, SCHEMA, Algorithm, Vector
from app.telemetry.catalog import DEPENDENCIES
from app.telemetry.models import Model

ROOT = Path(__file__).resolve().parents[3]
DIRECTORY = ROOT / "ml" / "artifacts"
PIN = Path(__file__).with_name("release.json")


class Evaluation(Model):
    dataset: str
    trained_at: str
    dataset_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    validation_f1: float = Field(ge=0, le=1)
    test_f1: float = Field(ge=0, le=1)
    test_recall: float = Field(ge=0, le=1)
    test_fpr: float = Field(ge=0, le=1)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class Reference(Model):
    center: Vector
    scale: Vector
    low: Vector
    high: Vector

    @model_validator(mode="after")
    def compatible(self) -> Self:
        if any(len(v) != len(FEATURES) for v in (self.center, self.scale, self.low, self.high)):
            raise ValueError("Reference schema")
        if min(self.scale) <= 0 or any(a > b for a, b in zip(self.low, self.high, strict=True)):
            raise ValueError("Invalid training range")
        return self


# Internal nodes contain a split feature, threshold and children. Leaves store adjusted depth.
Node = tuple[int, float, int, int]


class Release(Model):
    format: Literal[1]
    version: str
    schema_id: str
    features: tuple[str, ...]
    dataset_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    references: dict[str, Reference]
    trees: list[list[Node]] = Field(min_length=1, max_length=64)
    normalizer: float = Field(gt=0)
    algorithm: Algorithm
    threshold: float
    forest_threshold: float
    forest_id: str

    @model_validator(mode="after")
    def compatible(self) -> Self:
        if (
            self.schema_id != SCHEMA
            or self.features != FEATURES
            or self.references.keys() != DEPENDENCIES.keys()
        ):
            raise ValueError("Incompatible feature schema")
        for tree in self.trees:
            if not 1 <= len(tree) <= 511:
                raise ValueError("Invalid tree size")
            for index, (feature, value, left, right) in enumerate(tree):
                if feature == -1 and left == right == -1 and 0 <= value <= 256:
                    continue
                if not (0 <= feature < len(FEATURES) and index < left < right < len(tree)):
                    raise ValueError("Invalid tree structure")
        return self

    def forest_score(self, x: Vector) -> float:
        # sklearn's tree traversal evaluates float32 samples against float64 thresholds.
        sample = unpack("5f", pack("5f", *x))
        total = 0.0
        for tree in self.trees:
            node = tree[0]
            while node[0] >= 0:
                node = tree[node[2] if sample[node[0]] <= node[1] else node[3]]
            total += node[1]
        return float(2 ** (-total / (len(self.trees) * self.normalizer)))


def load_checked(path: Path, digest: str) -> Release:
    with path.open("rb") as stream:
        data = stream.read(2_000_001)
    if len(data) > 2_000_000 or sha256(data).hexdigest() != digest:
        raise ValueError("Artifact integrity")
    return Release.model_validate_json(data)


@lru_cache(maxsize=1)
def installed() -> tuple[Release, Evaluation] | None:
    try:
        pin = Evaluation.model_validate_json(PIN.read_bytes())
        release = load_checked(DIRECTORY / (pin.sha256 + ".json"), pin.sha256)
        if release.dataset_sha256 != pin.dataset_sha256:
            return None
        versioned = release.model_copy(update={"version": f"{release.version}+{pin.sha256[:12]}"})
        return versioned, pin
    except (OSError, ValueError, KeyError, TypeError):
        return None


def active() -> Release | None:
    pair = installed()
    return pair[0] if pair is not None else None


def path_adjustment(n: int) -> float:
    if n <= 2:
        return float(max(0, n - 1))
    return 2 * (math.log(n - 1) + 0.5772156649015329) - 2 * (n - 1) / n
