"""Check prior simulator and offline investigation evidence without publishing new fixtures."""

import json
import runpy
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def check(actual, filename):
    expected = json.loads((ROOT / "docs" / filename).read_bytes())
    if json.loads(json.dumps(actual)) != expected:
        raise ValueError("Replay mismatch in " + filename)
    print(filename, "matched")


def replay(folder):
    sys.path.insert(0, str(ROOT / "backend"))
    from training import diagnostics, investigation

    check(
        diagnostics.analyze(ROOT / "ml/datasets/processed" / diagnostics.DATASET),
        "ml/evidence/diagnostics.json",
    )
    original = investigation.FOLDER
    try:
        investigation.FOLDER = folder
        for label in ["m4-audit", *investigation.PARTITIONS]:
            investigation.run_partition(label)
            name = label + ".json"
            if (folder / name).read_bytes() != (original / name).read_bytes():
                raise ValueError("Replay mismatch in " + name)
            print(name, "matched byte for byte")
    finally:
        investigation.FOLDER = original
    for script, filename in (
        ("incidents", "testing/evidence/m6-incident-evaluation.json"),
        ("runbooks", "ai/retrieval-results.json"),
        ("briefings", "ai/briefing-results.json"),
    ):
        entry = runpy.run_path(str(ROOT / "scripts" / ("evaluate-" + script + ".py")))
        result = entry["score"]() if script == "runbooks" else entry["evaluate"](folder)
        check(result, filename)


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        replay(Path(tmp))
