"""Evaluate independent service points and one-to-one service episodes."""

from collections import defaultdict

import numpy as np
from sklearn.metrics import average_precision_score, precision_recall_curve

from training.corpus import Sample


def ratio(a, b):
    return a / b if b else None


def metrics(rows: list[Sample], scores, threshold: float):
    y = np.array([s.positive for s in rows])
    available = np.isfinite(scores)
    flagged = available & (scores >= threshold)
    tp, fp = int(sum(flagged & y)), int(sum(flagged & ~y))
    fn, tn = int(sum(~flagged & y)), int(sum(~flagged & ~y))
    eligible = y[available]
    return dict(
        tp=tp,
        fp=fp,
        tn=tn,
        fn=fn,
        precision=ratio(tp, tp + fp),
        recall=ratio(tp, tp + fn),
        f1=ratio(2 * tp, 2 * tp + fp + fn),
        fpr=ratio(fp, fp + tn),
        fnr=ratio(fn, tp + fn),
        prevalence=float(y.mean()),
        abstentions=int(sum(~available)),
        ap=float(average_precision_score(eligible, scores[available])) if eligible.any() else None,
    )


def calibrate(rows, scores, maximum_fpr: float = 0.01) -> float:
    # Validation-only search, all observed cut points. Abstentions stay negative.
    y = np.array([s.positive for s in rows])
    idx = np.flatnonzero(np.isfinite(scores))
    if not len(idx) or not 0 <= maximum_fpr <= 1:
        raise ValueError("Calibration needs finite scores and an FPR bound between zero and one")
    idx = idx[np.argsort(-scores[idx], kind="stable")]
    ends = np.r_[np.where(np.diff(scores[idx]) != 0)[0], len(idx) - 1]
    tp = np.cumsum(y[idx])[ends]
    fp = ends + 1 - tp
    f1 = 2 * tp / (ends + 1 + sum(y))
    eligible = fp / max(1, sum(~y)) <= maximum_fpr
    if not eligible.any():
        return float(np.nextafter(max(scores[idx]), np.inf))
    return float(scores[idx[ends[np.argmax(np.where(eligible, f1, -1))]]])


def episodes(rows, scores, threshold):
    streams = defaultdict(list)
    for row, score in zip(rows, scores, strict=True):
        streams[row.group, row.service].append((row.at, row.positive, score >= threshold))
    delays, misses, extras, matched, splits = [], 0, 0, 0, 0
    for stream in streams.values():
        starts = []
        last = None
        for at, _, flag in stream:
            if flag:
                if last is None or at - last > 10:
                    starts.append(at)
                last = at
        on = [at for at, positive, _ in stream if positive]
        hits = [at for at in starts if on and on[0] <= at <= on[-1]]
        if on and hits:
            delays.append(min(hits) - on[0])
            matched += 1
        elif on:
            misses += 1
        splits += max(0, len(hits) - 1)
        extras += len(starts) - int(bool(hits))
    hours = sum(not r.positive for r in rows) * 5 / 3600
    return dict(
        matched=matched,
        missed=misses,
        unmatched=extras,
        duplicate_starts=splits,
        recall=ratio(matched, matched + misses),
        precision=ratio(matched, matched + extras),
        unmatched_per_healthy_service_hour=ratio(extras, hours),
        delay_median_s=float(np.median(delays)) if delays else None,
        delay_p95_s=float(np.percentile(delays, 95)) if delays else None,
    )


def curve(rows, scores):
    valid = np.isfinite(scores)
    p, r, _ = precision_recall_curve(np.array([x.positive for x in rows])[valid], scores[valid])
    return [
        [float(r[i]), float(p[i])] for i in np.unique(np.linspace(0, len(p) - 1, 201, dtype=int))
    ]
