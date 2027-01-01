"""Audit a fresh training replay and render its empirical reliability diagram offline."""

import argparse
import json
import sys
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "docs/ml/evidence/outlook"


def reliability(bins):
    marks = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 780 480" role="img">',
        "<title>Traffic pressure · held-out simulator reliability</title>",
        (
            "<desc>Observed frequency versus mean score for nine nonempty bands. "
            "The 30 to 40 percent band was empty. Table at right gives sample counts.</desc>"
        ),
        '<rect width="780" height="480" rx="10" fill="#10212b"/>',
        '<g font-family="Segoe UI, sans-serif" font-size="14" fill="#dcf0f4">',
        '<text x="30" y="34" font-size="19">Traffic pressure · held-out simulator runs</text>',
        '<text x="30" y="65">Observed frequency</text>',
        '<text x="182" y="460">Mean score</text>',
        '<text x="490" y="65">Score band</text><text x="625" y="65">n</text>',
        '<text x="665" y="65">Observed</text>',
    ]
    for i in range(6):
        x, y = 68 + 64 * i, 408 - 64 * i
        marks.extend(
            [
                f'<path d="M68 {y}H388 M{x} 88V408" stroke="#314953"/>',
                f'<text x="{x}" y="433" text-anchor="middle">{i * 20}%</text>',
                f'<text x="54" y="{y + 5}" text-anchor="end">{i * 20}%</text>',
            ]
        )
    marks.append('<path d="M68 408L388 88" stroke="#a3bfc3" stroke-dasharray="6 4"/>')
    for i, b in enumerate(bins):
        x = 68 + 320 * b["predicted"]
        y = 408 - 320 * b["observed"]
        k = b["bin"] * 10
        marks.extend(
            [
                f'<circle cx="{x:.2f}" cy="{y:.2f}" r="6" fill="#60ddd0"/>',
                f'<text x="490" y="{100 + 34 * i}">{k}–{k + 10}%</text>',
                f'<text x="637" y="{100 + 34 * i}" text-anchor="end">{b["n"]}</text>',
                f'<text x="733" y="{100 + 34 * i}" text-anchor="end">{b["observed"]:.1%}</text>',
            ]
        )
    marks.extend(
        ['<text x="490" y="433">Dashed line · ideal agreement</text>', "</g></svg>"]
    )
    return "\n".join(marks) + "\n"


def replay_scores(report, manifest):
    """Score immutable local releases only after the original selection has been checked."""
    sys.path.insert(0, str(ROOT / "backend"))
    from app.prediction.registry import load
    from training.outlook import evaluate, forecast_errors
    from training.predictive_data import build, groups

    with TemporaryDirectory() as directory:
        test, meta = build([g for g in groups() if g.split == "test"], Path(directory))
    if meta != manifest["test"]:
        raise ValueError("Held-out observations changed")
    for release in report["releases"]:
        bundle = load(release["version"])
        if not bundle:
            raise ValueError("Pinned release unavailable")
        scores = {
            name: evaluate(model, test, name, tune=False)
            for name, model in bundle.risks.items()
        }
        # Lead-time histograms have integer keys in Python and string keys in JSON.
        if json.loads(json.dumps(scores, allow_nan=False)) != release["risks"]:
            raise ValueError("Held-out risk metrics changed")
    if forecast_errors(test) != report["forecasts"]:
        raise ValueError("Forecast errors changed")
    print(len(test), "examples matched both frozen releases and forecast errors.")


def verify(folder, score=False):
    report = json.loads((EVIDENCE / "evaluation.json").read_bytes())
    rerun = json.loads((folder / "evaluation.json").read_bytes())
    for obj in (report, rerun):
        for name in ("trained", "fit_and_validation_s", "total_s", "peak_mib"):
            obj.pop(name, None)
    if rerun != report:
        raise ValueError("Replay differs from reviewed evaluation")
    for filename, key in (
        ("manifest", "dataset_sha256"),
        ("selection", "selection_sha256"),
    ):
        raw = (folder / (filename + ".json")).read_bytes()
        if sha256(raw).hexdigest() != report[key]:
            raise ValueError("Unexpected split or selection digest")
    manifest = json.loads((folder / "manifest.json").read_bytes())
    for part in ("train", "validation", "test"):
        if (
            sha256((folder / (part + ".jsonl")).read_bytes()).hexdigest()
            != manifest[part]["sha256"]
        ):
            raise ValueError("Partition mismatch")
    for release in report["releases"]:
        digest = release["sha256"]
        if sha256((folder / (digest + ".json")).read_bytes()).hexdigest() != digest:
            raise ValueError("Release mismatch")
    print(
        "Three partitions, selection, model comparisons, test results and two artifacts match."
    )
    if score:
        replay_scores(report, manifest)
    return reliability(report["releases"][0]["risks"]["pressure"]["bins"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("run", type=Path)
    parser.add_argument("--plot", action="store_true")
    parser.add_argument("--score", action="store_true")
    args = parser.parse_args()
    svg = verify(args.run, args.score)
    path = EVIDENCE / "reliability.svg"
    if args.plot:
        path.write_bytes(svg.encode())
    elif path.read_text(encoding="utf8") != svg:
        raise ValueError("Reliability plot mismatch")
