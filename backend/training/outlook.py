"""One CPU, separate train/validation and final evaluation. Never writes the release pin."""

import argparse
import json
import os
import platform
import subprocess
from collections import Counter, defaultdict
from datetime import UTC, datetime
from hashlib import sha256
from importlib.metadata import version
from statistics import mean
from time import perf_counter

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score
from sklearn.preprocessing import StandardScaler
from sklearn.tree import DecisionTreeClassifier
from threadpoolctl import threadpool_limits

from app.config import ROOT
from app.prediction.core import (
    METHODS,
    METRICS,
    NAMES,
    SCHEMA,
    TARGETS,
    Bundle,
    Reference,
    Risk,
    forecast,
    should_open,
)
from app.telemetry.catalog import DEPENDENCIES
from training.corpus import canonical
from training.predictive_data import DATASET, SPLITS, build, groups, validate

OUT = ROOT / "ml/experiments/runs" / DATASET
CONFIG = {
    "tree": {"max_depth": 5, "min_samples_leaf": 80, "random_state": 511},
    "logistic": {"C": 0.1, "max_iter": 300, "solver": "lbfgs"},
    "prevalence": "per service",
}
VERSIONS = ("outlook-1", "outlook-2")


def candidates(rows, target):
    fitting = [r for r in rows if r.lead(target) is not None]
    x = np.array([r.x for r in fitting])
    y = np.array([int(bool(r.lead(target))) for r in fitting])
    prior = {
        s: mean(int(bool(r.lead(target))) for r in fitting if r.service == s) for s in DEPENDENCIES
    }
    scaler = StandardScaler().fit(x)
    fit = LogisticRegression(**CONFIG["logistic"]).fit(scaler.transform(x), y)
    w = fit.coef_[0] / scaler.scale_
    logistic = Risk(
        algorithm="logistic", weights=tuple(w), intercept=fit.intercept_[0] - w @ scaler.mean_
    )
    model = DecisionTreeClassifier(**CONFIG["tree"]).fit(x, y)
    tree = model.tree_
    nodes = []
    for i, left in enumerate(tree.children_left):
        if left == -1:
            counts = tree.value[i, 0]
            nodes.append((-1, counts[1] / sum(counts), -1, -1))
        else:
            nodes.append((tree.feature[i], tree.threshold[i], left, tree.children_right[i]))
    small = Risk(algorithm="tree", nodes=nodes)
    for exported, prob in (
        (logistic, fit.predict_proba(scaler.transform(x))[:, 1]),
        (small, model.predict_proba(x)[:, 1]),
    ):
        assert np.allclose([exported.score(r.service, r.x)[0] for r in fitting], prob, atol=1e-10)
    return [Risk(algorithm="prevalence", prior=prior), logistic, small]


def select_threshold(y, scores):
    # Suppress a weak operating point. Bound false positives on eligible windows.
    best = (0.0, 1.01)
    for threshold in np.arange(1, 20) / 20:
        hits = scores >= threshold
        tp = int(sum(hits & y))
        fp = int(sum(hits & ~y))
        if fp / (~y).sum() <= 0.04 and tp and tp / (tp + fp) >= 0.4:
            best = max(best, (2 * tp / (tp + fp + y.sum()), float(threshold)))
    return best[1]


def evaluate(model, rows, target, tune=False):
    eligible = [r for r in rows if r.lead(target) is not None]
    scores = np.array([model.score(r.service, r.x)[0] for r in eligible])
    y = np.array([bool(r.lead(target)) for r in eligible])
    if tune:
        model.threshold = select_threshold(y, scores)
    hit = scores >= model.threshold
    tn, fp, fn, tp = (int(np.sum(a & b)) for a, b in ((~y, ~hit), (~y, hit), (y, ~hit), (y, hit)))
    cals = []
    for i in range(10):
        mask = np.minimum(9, (scores * 10).astype(int)) == i
        if mask.any():
            cals.append(
                dict(
                    bin=i,
                    n=int(mask.sum()),
                    predicted=float(scores[mask].mean()),
                    observed=float(y[mask].mean()),
                )
            )
    last = {}
    events = {}
    false_alerts = 0
    for r, h in zip(eligible, hit, strict=True):
        key = (r.run, r.service)
        lead = r.lead(target)
        onset = (*key, r.at + lead, r.category)
        if lead:
            events.setdefault(onset, 0)
        if h:
            if should_open(r.at, last.get(key)):
                if lead:
                    events[onset] = max(events[onset], lead)
                else:
                    false_alerts += 1
            last[key] = r.at
    categories = defaultdict(Counter)
    for (*_, category), lead in events.items():
        categories[category]["warned" if lead else "missed"] += 1
    return dict(
        algorithm=model.algorithm,
        threshold=model.threshold,
        eligible=len(y),
        excluded_active=len(rows) - len(y),
        matrix=[[tn, fp], [fn, tp]],
        precision=tp / max(1, tp + fp),
        recall=tp / max(1, tp + fn),
        f1=2 * tp / max(1, 2 * tp + fp + fn),
        fpr=fp / max(1, tn + fp),
        average_precision=float(average_precision_score(y, scores)),
        roc_auc=float(roc_auc_score(y, scores)),
        brier=float(np.mean((scores - y) ** 2)),
        bins=cals,
        ece=sum(b["n"] * abs(b["predicted"] - b["observed"]) for b in cals) / len(y),
        leads=Counter(events.values()),
        by_run_category=categories,
        false_alerts=false_alerts,
        false_alerts_per_service_hour=false_alerts * 720 / len(rows),
    )


def forecast_errors(rows):
    result = {}
    for ahead in (5, 10):
        table = {}
        for i, name in enumerate(METRICS):
            samples = [r for r in rows if len(r.now) > i]
            observed = np.array([r.following[ahead // 5 - 1][i] for r in samples])
            table[name] = {}
            for method in METHODS:
                residual = (
                    np.array([forecast(r.x, name, method, ahead) for r in samples]) - observed
                )
                table[name][method] = dict(
                    n=len(samples),
                    mae=float(abs(residual).mean()),
                    rmse=float(np.sqrt(np.mean(residual**2))),
                )
        result[str(ahead)] = table
    return result


def reference(values):
    cuts = sorted(set(np.quantile(values, [0.1, 0.25, 0.5, 0.75, 0.9]).tolist()))
    return Reference(
        cuts=tuple(cuts),
        fractions=tuple(float(np.mean(np.array(values) <= v)) for v in cuts),
        count=len(values),
    )


def select(train, validation):
    metrics = forecast_errors(validation)
    choices = {
        h: {name: min(scores, key=lambda k: scores[k]["mae"]) for name, scores in table.items()}
        for h, table in metrics.items()
    }
    results = {}
    winners = {}
    pool = {}
    for target in TARGETS:
        pool[target] = candidates(train, target)
        table = {m.algorithm: evaluate(m, validation, target, True) for m in pool[target]}
        results[target] = table
        prior = table["prevalence"]["brier"]
        best = min(pool[target], key=lambda m: table[m.algorithm]["brier"])
        if table[best.algorithm]["brier"] >= 0.99 * prior:
            best = pool[target][0]
        winners[target] = best
    refs = {}
    for service in DEPENDENCIES:
        subset = [r for r in train if r.service == service]
        refs[service] = {
            name: reference([r.now[i] for r in subset])
            for i, name in enumerate(METRICS[: len(subset[0].now)])
        }
        for target, m in winners.items():
            refs[service][target] = reference(
                [m.score(service, r.x)[0] for r in subset if r.lead(target) is not None]
            )
    return (
        dict(methods=choices, risks=winners, references=refs),
        pool,
        dict(forecasts=metrics, risks=results),
    )


def restore(folder):
    from app.prediction.registry import DIRECTORY, checked, ledger

    book = ledger()
    if book is None:
        raise ValueError("Missing approved evaluation")
    DIRECTORY.mkdir(exist_ok=True, parents=True)
    for card in book.releases:
        name = card.sha256 + ".json"
        checked(folder / name, card, book.dataset_sha256)
        target = DIRECTORY / name
        if not target.exists():
            with target.open("xb") as f:
                f.write((folder / name).read_bytes())
        checked(target, card, book.dataset_sha256)


def run():
    start = perf_counter()
    stamp = datetime.now(UTC)
    folder = OUT / stamp.strftime("%Y%m%dT%H%M%S%fZ")
    folder.mkdir(parents=True)
    cohort = groups()
    validate(cohort)
    parts = {p: [g for g in cohort if g.split == p] for p in SPLITS}
    train, a = build(parts["train"], folder)
    validation, b = build(parts["validation"], folder)
    fit = perf_counter()
    chosen, pool, results = select(train, validation)
    frozen = dict(
        hyperparameters=CONFIG,
        validation=results,
        methods=chosen["methods"],
        selected={t: m.model_dump() for t, m in chosen["risks"].items()},
        conservative_floor=0.65,
        train=a,
        validation_data=b,
    )
    lock = canonical(frozen)
    (folder / "selection.json").write_bytes(lock)
    elapsed = perf_counter() - fit
    # The held-out observations do not exist until the selection record has been persisted.
    test, c = build(parts["test"], folder)
    manifest = dict(
        dataset=DATASET,
        schema_id=SCHEMA,
        steps=48,
        cadence=5,
        horizon=10,
        train=a,
        validation=b,
        test=c,
    )
    (folder / "manifest.json").write_bytes(canonical(manifest))
    checksum = sha256(canonical(manifest)).hexdigest()
    comparison = {
        t: {m.algorithm: evaluate(m, test, t) for m in models} for t, models in pool.items()
    }
    table = forecast_errors(test)
    releases = []
    for v in VERSIONS:
        bundle = Bundle(
            version=v,
            schema_id=SCHEMA,
            features=NAMES,
            horizon=10,
            dataset_sha256=checksum,
            **chosen,
        ).model_copy(deep=True)
        if v == VERSIONS[1]:
            for model in bundle.risks.values():
                model.threshold = max(0.65, model.threshold)
        raw = canonical(bundle.model_dump())
        digest = sha256(raw).hexdigest()
        (folder / (digest + ".json")).write_bytes(raw)
        releases.append(
            dict(
                version=v,
                sha256=digest,
                bytes=len(raw),
                risks={t: evaluate(m, test, t) for t, m in bundle.risks.items()},
            )
        )
    assert lock == (folder / "selection.json").read_bytes()
    report = dict(
        dataset=DATASET,
        dataset_sha256=checksum,
        trained=stamp.isoformat(),
        selection_sha256=sha256(lock).hexdigest(),
        config=CONFIG,
        validation=results,
        comparison=comparison,
        forecasts=table,
        by_profile={
            profile: forecast_errors([r for r in test if cohort[r.run].pattern == profile])
            for profile in ("steady", "burst", "diurnal")
        },
        releases=releases,
        methods=chosen["methods"],
        packages={p: version(p) for p in ("numpy", "scikit-learn", "scipy", "threadpoolctl")},
        python=platform.python_version(),
        fit_and_validation_s=elapsed,
        total_s=perf_counter() - start,
    )
    if os.name == "nt":
        report["peak_mib"] = (
            int(
                subprocess.check_output(
                    [
                        "powershell.exe",
                        "-NoProfile",
                        "-Command",
                        f"(Get-Process -Id {os.getpid()}).PeakWorkingSet64",
                    ]
                )
            )
            / 1048576
        )
    (folder / "evaluation.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    print(folder.name, checksum, report["total_s"], report.get("peak_mib"))
    for t, m in chosen["risks"].items():
        print(t, m.algorithm, m.threshold, comparison[t][m.algorithm]["matrix"])

    return folder


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--restore-pinned", action="store_true")
    args = parser.parse_args()
    with threadpool_limits(limits=1):
        output = run()
        if args.restore_pinned:
            restore(output)
