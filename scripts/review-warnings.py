"""Replay only validation observations with the two pinned pressure policies."""

import json
import sys
from collections import Counter
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))


def openings(rows, model, quiet):
    last = {}
    onsets = {}
    false = total = 0
    for row in rows:
        lead = row.lead("pressure")
        if lead is None:
            continue
        key = row.run, row.service
        onset = (*key, row.at + lead)
        if lead:
            onsets.setdefault(onset, 0)
        if model.score(row.service, row.x)[0] < model.threshold:
            continue
        if key not in last or row.at - last[key] > quiet:
            total += 1
            if lead:
                onsets[onset] = max(onsets[onset], lead)
            else:
                false += 1
        last[key] = row.at
    leads = Counter(onsets.values())
    return {
        "quiet_seconds": quiet,
        "opened": total,
        "false": false,
        "per_hour": round(false * 720 / len(rows), 4),
        "ten": leads[10],
        "five": leads[5],
        "missed": leads[0],
    }


def review():
    from app.prediction.registry import CANDIDATE, DEFAULT, ledger, load
    from training.outlook import evaluate
    from training.predictive_data import build, groups

    book = ledger()
    manifest = (
        (ROOT / "docs/ml/evidence/outlook/manifest.json")
        .read_bytes()
        .replace(b"\r\n", b"\n")
    )
    if not book or sha256(manifest).hexdigest() != book.dataset_sha256:
        raise ValueError("Dataset identity mismatch")
    with TemporaryDirectory() as folder:
        rows, partition = build(
            [g for g in groups() if g.split == "validation"], Path(folder)
        )
    if partition != json.loads(manifest)["validation"]:
        raise ValueError("Validation replay mismatch")
    print("validation", len(rows), partition["sha256"])
    for name in (DEFAULT, CANDIDATE):
        bundle = load(name, book)
        if not bundle:
            raise ValueError("Release unavailable")
        model = bundle.risks["pressure"]
        reference = evaluate(model, rows, "pressure")
        print(
            name,
            model.threshold,
            {
                k: round(reference[k], 5)
                for k in ("precision", "recall", "f1", "brier", "ece")
            },
        )
        for quiet in (0, 5, 10, 15, 20, 30, 60):
            result = openings(rows, model, quiet)
            if quiet == 15:
                counts = [reference["leads"][i] for i in (0, 5, 10)]
                if counts != [result["missed"], result["five"], result["ten"]] or (
                    result["false"] != reference["false_alerts"]
                ):
                    raise ValueError("Current opening policy mismatch")
            print(json.dumps(result))
        if name == DEFAULT:
            # Only exploratory validation comparisons. No policy is saved or rescored on test.
            for threshold in (0.45, 0.50, 0.55, 0.60):
                trial = model.model_copy(update={"threshold": threshold})
                print(
                    "validation threshold",
                    threshold,
                    json.dumps(openings(rows, trial, 15)),
                )


if __name__ == "__main__":
    review()
