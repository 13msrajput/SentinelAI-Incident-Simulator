"""Cold imports and warm numeric controls, via stdin inside an offline API container."""

import json
import math
import os
import secrets
import sqlite3
import sys
from pathlib import Path
from statistics import median
from time import perf_counter, process_time


def measure():
    # Use a synthetic profile without opening a socket or running the lifespan task.
    if Path.cwd() != Path("/srv/backend"):
        raise SystemExit("Run only in the local Linux image with --network none")
    os.environ.update(
        SENTINEL_PROFILE="rehearsal",
        API_HOST="sentinel-rehearsal.onrender.com",
        ALLOWED_ORIGINS="https://sentinel-rehearsal.vercel.app",
        DATABASE_URL="postgresql+psycopg://sentinel_api:"
        + secrets.token_hex(24)
        + "@pg:5432/rehearsal",
    )
    start, cpu = perf_counter(), process_time()
    from app.detection.artifact import active
    from app.main import app
    from app.prediction.core import METRICS, forecast, project
    from app.prediction.registry import CANDIDATE, DEFAULT, load

    result = {
        "import_wall_ms": round(1000 * (perf_counter() - start), 2),
        "import_cpu_ms": round(1000 * (process_time() - cpu), 2),
    }

    def sample(key, count, operation):
        times = []
        for _ in range(count):
            begin = perf_counter()
            value = operation()
            times.append(1000 * (perf_counter() - begin))
            assert value is not None
        result[key] = {
            "n": count,
            "median_ms": round(median(times), 5),
            "p95_ms": round(sorted(times)[math.ceil(0.95 * count) - 1], 5),
        }

    sample("detector_validation", 10, active)
    for release in (DEFAULT, CANDIDATE):
        sample(release + "_validation", 10, lambda name=release: load(name))
    detector = active()
    bundle = load(DEFAULT)
    assert detector and bundle
    observation = (17.0, 0.2, 42.0, 14.0, 34.0, 56.0)
    vector = project([(5 * i, observation) for i in range(6)], 25)
    assert vector
    sample("detector_score", 500, lambda: detector.forest_score(observation[:5]))
    sample(
        "numeric_forecasts",
        500,
        lambda: [
            forecast(vector, k, choices[k], int(h))
            for h, choices in bundle.methods.items()
            for k in METRICS
        ],
    )
    result["numerical_modules"] = sorted(
        set(sys.modules) & {"numpy", "scipy", "sklearn", "torch", "threadpoolctl"}
    )
    result["native_math_libraries"] = sorted(
        {
            p
            for p in ["openblas", "libgomp", "libmkl", "libomp"]
            if p in Path("/proc/self/maps").read_text().lower()
        }
    )
    result["threads"] = len(list(Path("/proc/self/task").iterdir()))
    with sqlite3.connect(":memory:") as database:
        result["sqlite_fts5"] = database.execute(
            "SELECT sqlite_compileoption_used('ENABLE_FTS5')"
        ).fetchone()[0]
    result["sqlite"] = sqlite3.sqlite_version
    result["python"] = sys.version.split()[0]
    app.state.database.dispose()
    print(json.dumps(result))


if __name__ == "__main__":
    measure()
