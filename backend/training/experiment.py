"""Run from backend with python -m training.experiment. Writes only ignored local outputs."""

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
from datetime import UTC, datetime
from importlib.metadata import version
from tempfile import NamedTemporaryFile
from time import perf_counter, process_time

import numpy as np
from sklearn.ensemble import IsolationForest
from threadpoolctl import threadpool_limits

from app.detection.artifact import DIRECTORY, ROOT, Reference, Release, path_adjustment
from app.detection.features import FEATURES, SCHEMA, STATISTICS, statistic
from app.telemetry.catalog import DEPENDENCIES
from training.corpus import DATASET, canonical, groups, prepare
from training.evaluation import calibrate, curve, episodes, metrics

SEED = 3419
OUT = ROOT / "ml/experiments/runs" / DATASET


def source_revision() -> str | None:
    """Leave the revision unset in an unpacked source distribution."""
    if not (ROOT / ".git").exists():
        return None
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--verify", "HEAD"], cwd=ROOT, text=True
        ).strip()
    except (FileNotFoundError, subprocess.CalledProcessError):
        return None


def reference(rows):
    result = {}
    for service in DEPENDENCIES:
        data = np.array([r.x for r in rows if r.service == service])
        low, center, high = np.percentile(data, [1, 50, 99], axis=0)
        result[service] = Reference(
            center=tuple(center),
            scale=tuple(np.maximum(data.std(0), 0.1)),
            low=tuple(low),
            high=tuple(high),
        )
    return result


def encode_forest(forest):
    trees = []
    for estimator in forest.estimators_:
        t = estimator.tree_
        depth = t.compute_node_depths() - 1
        trees.append(
            [
                (-1, float(depth[i] + path_adjustment(int(t.n_node_samples[i]))), -1, -1)
                if t.children_left[i] < 0
                else (
                    int(t.feature[i]),
                    float(t.threshold[i]),
                    int(t.children_left[i]),
                    int(t.children_right[i]),
                )
                for i in range(t.node_count)
            ]
        )
    return trees


def score(name, rows, references, fitted):
    if name in fitted:
        mask = [i for i, r in enumerate(rows) if r.x is not None]
        scores = np.full(len(rows), np.nan)
        scores[mask] = -fitted[name].score_samples(np.float32([rows[i].x for i in mask]))
        return scores
    return np.array(
        [
            statistic(
                name, r.x, r.history, references[r.service].center, references[r.service].scale
            )
            if r.x
            else np.nan
            for r in rows
        ]
    )


def run(maximum_fpr: float = 0.01) -> None:
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    record = OUT / run_id
    record.mkdir(parents=True)
    start, cpu = perf_counter(), process_time()
    samples, manifest = prepare(ROOT / "ml/datasets/processed" / DATASET)
    elapsed = perf_counter() - start
    group = groups()
    by_split = {
        p: [r for r in samples if group[r.group].partition == p]
        for p in ("train", "validation", "test")
    }
    train = [r for r in by_split["train"] if not r.positive and r.x is not None]
    ref = reference(train)
    feature_matrix = np.float32([r.x for r in train])
    val = by_split["validation"]
    fitted, candidate = {}, {}
    for size, n in [(32, 128), (64, 256)]:
        name = f"if-{size}-{n}"
        begin = perf_counter()
        fitted[name] = IsolationForest(
            n_estimators=size,
            max_samples=n,
            max_features=1.0,
            contamination="auto",
            random_state=SEED,
            n_jobs=1,
        ).fit(feature_matrix)
        candidate[name] = dict(trees=size, max_samples=n, fit_seconds=perf_counter() - begin)
    thresholds, results = {}, {}
    for name in [*STATISTICS, *fitted]:
        scores = score(name, val, ref, fitted)
        threshold = calibrate(val, scores, maximum_fpr)
        thresholds[name] = threshold
        results[name] = dict(
            threshold=threshold,
            validation=metrics(val, scores, threshold),
            validation_events=episodes(val, scores, threshold),
        )

    def rank(name):
        v = results[name]["validation"]
        return v["f1"], -v["fpr"]

    winner = max(results, key=rank)
    best_forest = max(fitted, key=rank)
    release = Release(
        format=1,
        version="commerce-detector-v1",
        schema_id=SCHEMA,
        features=FEATURES,
        dataset_sha256=manifest["dataset_sha256"],
        references=ref,
        trees=encode_forest(fitted[best_forest]),
        normalizer=path_adjustment(fitted[best_forest].max_samples_),
        algorithm="isolation_forest" if winner in fitted else winner,
        threshold=thresholds[winner],
        forest_threshold=thresholds[best_forest],
        forest_id=best_forest,
    )
    data = canonical(release.model_dump(mode="json"))
    digest = hashlib.sha256(data).hexdigest()
    DIRECTORY.mkdir(parents=True, exist_ok=True)
    # Save the operating point before evaluating held-out runs.
    (record / "selection.json").write_bytes(
        canonical(
            dict(
                winner=winner,
                sha256=digest,
                thresholds=thresholds,
                criterion=f"max validation F1 at FPR <= {maximum_fpr:.6g} fraction",
            )
        )
    )
    test = by_split["test"]
    for name, entry in results.items():
        scores = score(name, test, ref, fitted)
        entry.update(
            test=metrics(test, scores, thresholds[name]),
            test_events=episodes(test, scores, thresholds[name]),
            pr_curve=curve(test, scores),
        )
    scores = score(winner, test, ref, fitted)
    strata = {}
    for key, values in {
        "service": [r.service for r in test],
        "scenario": [group[r.group].scenario or "normal" for r in test],
        "pattern": [group[r.group].pattern for r in test],
        "intensity": [str(group[r.group].intensity) for r in test],
        "missing": [str(group[r.group].missing) for r in test],
    }.items():
        strata[key] = {}
        for v in sorted(set(values)):
            ix = [i for i, label in enumerate(values) if label == v]
            strata[key][v] = metrics([test[i] for i in ix], scores[ix], thresholds[winner])
    timed = []
    saved = []
    for row in test:
        if row.x:
            begin = perf_counter()
            saved.append(release.forest_score(row.x))
            timed.append((perf_counter() - begin) * 1e6)
    native = score(best_forest, test, ref, fitted)
    error = float(np.max(np.abs(np.array(saved) - native[np.isfinite(native)])))
    if error > 1e-10:
        raise ValueError(f"Serving parity failed: {error}")
    # A reader sees a complete, parity-checked file even during a concurrent rerun.
    with NamedTemporaryFile(dir=DIRECTORY, delete=False) as staged:
        staged.write(data)
    os.replace(staged.name, DIRECTORY / (digest + ".json"))
    validation = results[winner]["validation"]
    public = dict(
        dataset=DATASET,
        trained_at=datetime.now(UTC).isoformat(),
        dataset_sha256=manifest["dataset_sha256"],
        validation_f1=validation["f1"],
        test_f1=results[winner]["test"]["f1"],
        test_recall=results[winner]["test"]["recall"],
        test_fpr=results[winner]["test"]["fpr"],
        sha256=digest,
    )
    (record / "release.json").write_bytes(canonical(public))
    matrix = np.array([r.x for r in by_split["train"] if r.x])
    eda = dict(
        partition="train",
        feature_order=FEATURES,
        percentiles_1_50_99=np.percentile(matrix, [1, 50, 99], axis=0).tolist(),
        correlations=np.corrcoef(matrix.T).tolist(),
        references={k: v.model_dump() for k, v in ref.items()},
        healthy_fitting_rows=len(train),
        positive=sum(r.positive for r in by_split["train"]),
        missing=manifest["missing"],
        counts=manifest["counts"],
    )
    for filename, content in [("eda.json", eda), ("dataset.json", manifest)]:
        (record / filename).write_bytes(canonical(content))
    report = dict(
        id=DATASET + "-3419-" + run_id,
        dataset=DATASET,
        git=source_revision(),
        python=sys.version.split()[0],
        packages={
            p: version(p)
            for p in ["scikit-learn", "numpy", "scipy", "joblib", "threadpoolctl", "narwhals"]
        },
        platform=platform.platform(),
        seed=SEED,
        n_jobs=1,
        validation_winner=winner,
        forest=best_forest,
        configs=candidate,
        candidates=results,
        held_out_slices=strata,
        artifact_bytes=len(data),
        artifact_sha256=digest,
        forest_parity_max_abs_error=error,
        generation_seconds=elapsed,
        total_seconds=perf_counter() - start,
        cpu_seconds=process_time() - cpu,
        forest_score_us_p50_p95=np.percentile(timed, [50, 95]).tolist(),
    )
    if os.name == "nt":
        report["peak_working_set_bytes"] = int(
            subprocess.check_output(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-Command",
                    f"(Get-Process -Id {os.getpid()}).PeakWorkingSet64",
                ]
            )
        )
    (record / "experiment.json").write_bytes(canonical(report))
    print(
        json.dumps(
            {
                **public,
                "selected": winner,
                "best_forest": best_forest,
                "test": results[winner]["test"],
                "episodes": results[winner]["test_events"],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--maximum-validation-fpr",
        type=float,
        default=0.01,
        help="Maximum healthy validation fraction flagged (reviewed value 0.01)",
    )
    options = parser.parse_args()
    if not 0 <= options.maximum_validation_fpr <= 1:
        parser.error("maximum-validation-fpr must be in [0,1]")
    with threadpool_limits(limits=1):
        run(options.maximum_validation_fpr)
