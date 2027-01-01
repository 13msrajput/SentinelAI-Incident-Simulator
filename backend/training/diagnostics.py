"""Audit the saved metric/label join and evaluate the frozen serving artifact by entire run."""

import hashlib
import json
from collections import Counter, defaultdict
from dataclasses import asdict
from itertools import groupby
from pathlib import Path

import numpy as np

from app.detection.artifact import ROOT, active
from app.detection.features import FEATURES, LOOKBACK, extract, statistic
from app.telemetry.catalog import DEPENDENCIES, UNITS
from training.corpus import DATASET, STEPS, canonical, groups, validate_groups


def analyze(folder: Path) -> dict:
    manifest = json.loads((folder / "manifest.json").read_bytes())
    for name in ("metrics.jsonl", "truth.jsonl"):
        if hashlib.sha256((folder / name).read_bytes()).hexdigest() != manifest["checksums"][name]:
            raise ValueError("Dataset checksum mismatch")
    cohort = groups()
    validate_groups(cohort)
    release = active()
    digest = hashlib.sha256(canonical(manifest["checksums"])).hexdigest()
    if (
        release is None
        or release.dataset_sha256 != digest
        or manifest["dataset_sha256"] != digest
        or manifest["groups"] != [asdict(g) for g in cohort]
    ):
        raise ValueError("Expected the reviewed release and its dataset")
    last = {}
    history = defaultdict(list)
    missing = Counter()
    per_scenario = defaultdict(list)
    # First training run configured for this fault, chosen by manifest order.
    trace_group = next(
        g for g in cohort if g.partition == "train" and g.scenario == "database_pool_exhaustion"
    )
    trace = []
    conf = defaultdict(Counter)
    folded = defaultdict(list)
    invalid = duplicates = gaps = missing_positive = 0
    with (
        (folder / "metrics.jsonl").open() as observations,
        (folder / "truth.jsonl").open() as labels,
    ):
        for a, b in zip(observations, labels, strict=True):
            key, values = json.loads(a)
            joined, positive = json.loads(b)
            if key != joined:
                raise ValueError("Observation and ground truth keys disagree")
            i, s, at = key
            group = cohort[i]
            if s not in DEPENDENCIES or not group.start <= at < group.start + STEPS * 5:
                raise ValueError("Out of group")
            prev = last.get((i, s))
            if prev is not None:
                duplicates += int(at == prev)
                gaps += int(at - prev != 5)
            last[i, s] = at
            expected = UNITS.keys() if s == "database" else UNITS.keys() - {"pool_utilization"}
            missing.update(expected - values.keys())
            x = extract(values)
            if i == trace_group.index and s == "database":
                trace.append(
                    dict(
                        seconds=at - group.start,
                        latency_ms=values.get("latency_mean"),
                        affected=positive,
                    )
                )
            invalid += int(x is None and expected <= values.keys())
            if group.partition == "train" and x:
                per_scenario[(group.scenario if positive else "healthy")].append(x)
            if group.partition != "test":
                continue
            hit = False
            if x is not None:
                if release.algorithm == "isolation_forest":
                    score = release.forest_score(x)
                else:
                    prior = history[i, s]
                    prior[:] = [(t, v) for t, v in prior if 0 < at - t <= LOOKBACK]
                    ref = release.references[s]
                    score = statistic(
                        release.algorithm, x, [v for _, v in prior], ref.center, ref.scale
                    )
                    prior.append((at, x))
                hit = score >= release.threshold
            missing_positive += int(positive and x is None)
            conf[i][("tp" if positive else "fp") if hit else ("fn" if positive else "tn")] += 1
            folded[i].append((at, hit, positive))
    if invalid or duplicates or gaps:
        raise ValueError("Invalid, duplicate or irregular observations")
    starts = matched = extra = missed = 0
    run_delays = []
    for stream in folded.values():
        alerts = []
        interval = []
        last_hit = None
        for at, points in groupby(stream, key=lambda item: item[0]):
            items = list(points)
            if any(p[2] for p in items):
                interval.append(at)
            if any(p[1] for p in items):
                if last_hit is None or at - last_hit > 10:
                    alerts.append(at)
                last_hit = at
        hits = [t for t in alerts if interval and interval[0] <= t <= interval[-1]]
        if hits:
            matched += 1
            run_delays.append(hits[0] - interval[0])
        missed += int(bool(interval) and not hits)
        extra += len(alerts) - int(bool(hits))
        starts += len(alerts)
    # Cluster bootstrap samples independent held-out runs, preserving their complete timelines.
    counts = np.array([[c[k] for k in ("tp", "fp", "fn")] for c in conf.values()])
    totals = counts[np.random.default_rng(3419).integers(0, len(counts), (2000, len(counts)))].sum(
        1
    )
    tp, fp, fn = totals.T
    return dict(
        scoped_streams=len(last),
        invalid=invalid,
        duplicates=duplicates,
        irregular_intervals=gaps,
        missing_metrics=dict(missing),
        median_training_features_by_scenario={
            name: np.median(values, axis=0).tolist() for name, values in per_scenario.items()
        },
        feature_order=FEATURES,
        training_database_trace=dict(group=trace_group.index, seed=trace_group.seed, points=trace),
        held_out_missing_positive=missing_positive,
        run_cluster_bootstrap_f1_95=np.quantile(
            2 * tp / (2 * tp + fp + fn), [0.025, 0.975]
        ).tolist(),
        run_alerts=dict(
            starts=starts,
            matched_injections=matched,
            missed_injections=missed,
            unmatched_starts=extra,
            first_detection_delays_s=run_delays,
        ),
    )


if __name__ == "__main__":
    result = analyze(ROOT / "ml/datasets/processed" / DATASET)
    path = ROOT / "ml/experiments/runs" / DATASET / "diagnostics.json"
    path.write_bytes(canonical(result))
    print(json.dumps(result, indent=2))
