"""Replay isolated M5 seed partitions and audit M4 group starts without changing its artifacts."""

import argparse
import hashlib
import json
import random
from collections import Counter, defaultdict
from statistics import mean, median
from uuid import NAMESPACE_URL, uuid5

from app.config import ROOT
from app.detection.artifact import active
from app.detection.features import extract
from app.detection.online import predict
from app.investigation.correlation import VERSION, correlate
from app.investigation.graph import Edge, reverse_paths
from app.investigation.queries import project
from app.telemetry.catalog import DEPENDENCIES, SCENARIOS
from app.telemetry.models import Log, Metric, Notice, Run, Span
from app.telemetry.simulator import generate, truth
from training.corpus import DATASET, canonical, groups

PARTITIONS = {"development": (0, 16), "validation": (16, 32), "held-out": (32, 64)}
EDGES = [Edge(caller=k, dependency=v, declared=True) for k, vs in DEPENDENCIES.items() for v in vs]
STEPS = 26
CHECKPOINT = 12
FOLDER = ROOT / "docs/ml/evidence/investigation"
SCENARIO_ORDER = [*SCENARIOS, None]


def baseline(frames):
    episodes = []
    for at, hits in sorted(frames.items()):
        if not hits:
            continue
        if not episodes or at - episodes[-1][-1] > 10:
            episodes.append([])
        episodes[-1].append(at)
    return episodes


def frozen_m4(detector):
    directory = ROOT / "ml/datasets/processed" / DATASET
    manifest = json.loads((directory / "manifest.json").read_bytes())
    for name, digest in manifest["checksums"].items():
        assert hashlib.sha256((directory / name).read_bytes()).hexdigest() == digest
    with (directory / "metrics.jsonl").open() as f:
        by_run = defaultdict(lambda: defaultdict(list))
        for line in f:
            (i, s, at), values = json.loads(line)
            if i < 64:
                continue
            x = extract(values)
            if x and detector.forest_score(x) >= detector.threshold:
                by_run[i][at].append(s)
    counts = Counter()
    cases = []
    for g in groups()[64:]:
        start = g.start + g.onset * 5
        end = start + g.duration * 5
        matched = False
        for episode in baseline(by_run[g.index]):
            a, b = episode[0], episode[-1]
            if g.scenario and start <= a < end:
                category = "fragment" if matched else "matched"
                matched = True
            elif g.scenario and a < start <= b:
                category = "premature_continuing"
            else:
                category = "background_only"
            counts[category] += 1
            cases.append(
                dict(
                    run=g.index,
                    offset_s=a - g.start,
                    last_s=b - g.start,
                    category=category,
                    hit_intervals=len(episode),
                )
            )
    return dict(counts=dict(counts), episodes=cases)


def matching(starts, on, end, positive):
    eligible = sorted(t for t in starts if positive and on <= t < end)
    return dict(
        groups=len(starts),
        matched=int(bool(eligible)),
        unmatched=len(starts) - bool(eligible),
        missed=int(positive and not eligible),
        split=max(0, len(eligible) - 1),
        delay_s=(eligible[0] - on if eligible else None),
    )


def case(index, detector):
    seed = 913771 + 137 * index
    wid = uuid5(NAMESPACE_URL, f"sentinel-investigation-v1/{seed}")
    start = 1735689600 + index * 1200
    scenario = SCENARIO_ORDER[index % 16]
    onset = 8 + seed % 4
    duration = 6 + seed % 5
    run = Run(
        id=uuid5(wid, "run"),
        started=start,
        seed=seed,
        pattern=("steady", "burst", "diurnal")[index % 3],
        step=0,
        version=1,
        state="running",
        fault=None,
    )
    label = (
        truth(dict(scenario=scenario, start_step=onset, duration=duration, end_step=None))
        if scenario
        else None
    )
    # Sensor stress applies to every interval. Metric dropout leaves sampled spans intact.
    gain = (0.4, 0.7, 1.0)[(index // 2) % 3]
    frames = {}
    complete = set()
    health = {}
    identity = hashlib.sha256()
    for step in range(STEPS):
        run.step = step
        run.fault = label if onset <= step < onset + duration else None
        batch = generate(wid, run)
        measures = defaultdict(dict)
        anchors, spans, logs = {}, {}, {}
        for event in batch.events:
            s = event.service_id
            p = event.payload
            if isinstance(p, Metric):
                measures[s][p.name] = p.value
                if p.name == "latency_mean":
                    anchors[s] = event
            elif isinstance(p, Span):
                spans[s] = p
            elif isinstance(p, Log) and event.severity == "error":
                logs[s] = str(event.event_id)
            elif isinstance(p, Notice) and p.type == "health" and step == CHECKPOINT:
                health[s] = p.message
        at = start + 5 * step
        frames[at] = []
        valid = 0
        for s, m in measures.items():
            noise = random.Random(f"sensor/{seed}/{step}/{s}")
            m["latency_mean"] = max(0, 15 + gain * (m["latency_mean"] - 15))
            m["error_count"] = round(gain * m["error_count"])
            if noise.random() < 0.022:
                m["latency_mean"] += noise.uniform(20, 90)
            if index % 4 == 0 and noise.random() < 0.06:
                del m[noise.choice(sorted(m))]
            anchor = anchors[s]
            p = predict(detector, s, at, anchor.event_id, m, [])
            identity.update(
                canonical([s, at, m, anchor.trace_id, spans[s].model_dump(), logs.get(s)])
            )
            valid += p.status == "scored"
            hit = project(p, anchor.trace_id, spans[s].status == "error", logs.get(s))
            if hit:
                frames[at].append(hit)
        if valid == len(measures):
            complete.add(at)
    until = start + CHECKPOINT * 5
    available = {t: h for t, h in frames.items() if t <= until}
    observed = correlate(available, EDGES, {t for t in complete if t <= until})
    selected = observed[0] if observed and observed[0].recovered is None else None
    rankings = {
        "graph": [c.service for c in selected.candidates]
        if selected and selected.state == "ranked"
        else []
    }
    # All baselines inspect the same five-second samples available by the blind review time.
    signals = [h for t, hs in available.items() if until - 15 <= t for h in hs]
    for name, key in (
        ("highest_score", lambda h: (-h.score, h.service)),
        ("earliest", lambda h: (h.at, h.service)),
        ("error_rate", lambda h: (-h.error_pct, h.service)),
    ):
        rankings[name] = list(dict.fromkeys(h.service for h in sorted(signals, key=key)))
    origin = label.origin if label else None
    expected = set(label.affected) - {origin} if label else set()
    chosen = rankings["graph"][0] if rankings["graph"] else None
    potential = reverse_paths(EDGES, chosen) if chosen else {}
    actual = {s for s in potential if health.get(s) == "degraded"}
    direct_callers = {s for s in expected if origin in DEPENDENCIES[s]}

    def confusion(predicted, target):
        return [len(predicted & target), len(predicted - target), len(target - predicted)]

    result = {}
    for k, starts in (
        ("m4", [ep[0] for ep in baseline(frames)]),
        ("span_only", [g.opened for g in correlate(frames, EDGES, complete, corroborate=False)]),
        ("m5", [g.opened for g in correlate(frames, EDGES, complete)]),
    ):
        result[k] = matching(starts, start + 5 * onset, start + 5 * (onset + duration), bool(label))
    return dict(
        index=index,
        seed=seed,
        scenario=scenario,
        origin=origin,
        pattern=run.pattern,
        onset=onset,
        duration=duration,
        metric_gain=gain,
        sha256=identity.hexdigest(),
        truth_sha256=hashlib.sha256(
            canonical([origin, sorted(expected), onset, duration])
        ).hexdigest(),
        ranks={k: (v.index(origin) + 1 if origin in v else None) for k, v in rankings.items()},
        candidates=rankings["graph"],
        state=selected.state if selected else "insufficient",
        origin_in_candidates=bool(
            selected and any(c.service == origin for c in selected.candidates)
        ),
        impact=confusion(actual, expected),
        exposure=confusion(set(potential), expected),
        direct=confusion(
            {s for s, p in potential.items() if len(p) == 2},
            direct_callers,
        ),
        transitive=confusion(
            {s for s, p in potential.items() if len(p) > 2},
            expected - direct_callers,
        ),
        **result,
    )


def summarize(rows):
    positives = [r for r in rows if r["origin"]]
    ranking = {}
    for name in positives[0]["ranks"]:
        ranks = [r["ranks"][name] for r in positives]
        ranking[name] = dict(
            top1=mean(i == 1 for i in ranks),
            top3=mean(i is not None and i <= 3 for i in ranks),
            mrr=mean(1 / i if i else 0 for i in ranks),
            median_rank_when_present=median(i for i in ranks if i),
        )
    confident = [r for r in positives if r["state"] == "ranked"]
    group_stats = {}
    for name in ("m4", "span_only", "m5"):
        metrics = [r[name] for r in rows]
        group_stats[name] = {
            k: sum(r[k] for r in metrics)
            for k in ("groups", "matched", "unmatched", "missed", "split")
        }
        delays = [r["delay_s"] for r in metrics if r["delay_s"] is not None]
        group_stats[name]["median_delay_s"] = median(delays) if delays else None
    impact = {}
    for field in ("impact", "exposure", "direct", "transitive"):
        tp, fp, fn = map(sum, zip(*(r[field] for r in positives), strict=True))
        impact[field] = dict(
            tp=tp,
            overprediction=fp,
            underprediction=fn,
            precision=tp / max(1, tp + fp),
            recall=tp / max(1, tp + fn),
            f1=2 * tp / max(1, 2 * tp + fp + fn),
        )
    return dict(
        runs=len(rows),
        injections=len(positives),
        observations=len(rows) * STEPS * 11,
        ranking=ranking,
        correlation=group_stats,
        impact=impact,
        abstentions=len(positives) - len(confident),
        candidate_coverage=mean(r["origin_in_candidates"] for r in positives),
        conditional_top1=mean(r["ranks"]["graph"] == 1 for r in confident) if confident else None,
    )


def run_partition(partition):
    detector = active()
    assert detector and detector.algorithm == "isolation_forest"
    FOLDER.mkdir(exist_ok=True, parents=True)
    if partition == "m4-audit":
        report = frozen_m4(detector)
    else:
        lo, hi = PARTITIONS[partition]
        rows = [case(i, detector) for i in range(lo, hi)]
        report = dict(
            dataset="investigation-commerce-v1",
            partition=partition,
            algorithm=VERSION,
            detector=detector.version,
            steps=STEPS,
            review_step=CHECKPOINT,
            rows=rows,
            summary=summarize(rows),
        )
    (FOLDER / (partition + ".json")).write_bytes(canonical(report))
    print(json.dumps(report.get("summary", report.get("counts")), indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("partition", choices=[*PARTITIONS, "m4-audit"])
    run_partition(parser.parse_args().partition)
