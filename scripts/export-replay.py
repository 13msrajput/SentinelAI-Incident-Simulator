"""Project fresh, isolated M12 captures into a closed, public replay schema."""

import argparse
import hashlib
import json
import re
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "frontend/portfolio/evidence"
RAW = ROOT / ".local/replay-check/raw"
RUNS = {
    "database_pool_exhaustion": ("database", "pool_utilization"),
    "cpu_saturation": ("checkout", "cpu_utilization"),
    "memory_pressure": ("product", "memory_utilization"),
}
HISTORY = [
    "proposed",
    "awaiting_approval",
    "approved",
    "executing",
    "verifying",
    "succeeded",
]
SCHEMA = "sentinel-replay-v1"
Record = dict[str, Any]


def require(condition: object, reason: str) -> None:
    if not condition:
        raise ValueError(reason)


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def pick(obj: Record, *names: str) -> Record:
    return {k: obj[k] for k in names}


def encode(obj: Record) -> bytes:
    return (
        json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        + "\n"
    ).encode()


def models(raw: Record) -> Record:
    ledger = raw["models"]["ledger"]
    detector = raw["detector"]
    releases = ledger["releases"]
    require(
        all(r["verified"] for r in releases) and detector["available"],
        "Unverified release",
    )

    def risk(card: Record) -> Record:
        return pick(card, "algorithm", "precision", "recall", "f1", "matrix", "leads")

    return {
        "schema": SCHEMA,
        "detector": pick(detector, "version", "algorithm", "evaluation"),
        "outlook": [
            {
                **pick(r, "version", "sha256", "status"),
                "pressure": risk(r["risks"]["pressure"]),
                "degradation": risk(r["risks"]["degradation"]),
            }
            for r in releases
        ],
        "limitations": ledger["limitations"],
        "ledgerHash": sha(
            (ROOT / "docs/ml/evidence/outlook/evaluation.json").read_bytes()
        ),
    }


def report(raw: Record, start: int) -> Record:
    r = raw["report"]["report"]
    require(
        r["mode"] == "deterministic" and raw["report"]["state"] == "complete",
        "Missing report",
    )
    require(
        r["incident"] == raw["incident"]["id"]
        and r["workspace"] == raw["receipt"]["proposal"]["workspace"],
        "Report scope",
    )
    claims = []
    for claim in r["claims"]:
        source = r["sources"][claim["citation"]]
        fields = source["fields"]
        safe = {
            k: fields[k]
            for k in (
                "status",
                "severity",
                "services",
                "revision",
                "recovery",
                "detector",
                "ranking",
                "health",
                "service",
                "score",
                "position",
                "state",
                "algorithm",
                "conflicting_dependencies",
                "threshold",
                "error_pct",
                "latency_ms",
                "saturated",
                "span_error",
                "paths",
                "section",
                "excerpt",
                "version",
                "start",
                "end",
            )
            if k in fields
        }
        if "payload" in fields:
            safe.update(
                {
                    k: v
                    for k, v in fields["payload"].items()
                    if k
                    in (
                        "message",
                        "operation",
                        "duration_ms",
                        "status",
                        "name",
                        "value",
                        "unit",
                        "type",
                    )
                }
            )
            safe["offset_ms"] = round(
                (datetime.fromisoformat(fields["occurred_at"]).timestamp() - start)
                * 1000
            )
        for k in ("at", "first_tick"):
            if k in fields:
                safe["interval_s"] = fields[k] - start
        require(safe, "Empty citation")
        claims.append(
            {
                "section": claim["section"],
                "text": claim["text"].replace(
                    raw["incident"]["reference"], "The incident"
                ),
                "title": source["title"],
                "fields": safe,
            }
        )
    return {
        **pick(r, "mode", "generator", "retrieval", "snapshot", "gaps"),
        "claims": claims,
    }


def project(key: str, raw: Record) -> Record:
    service, metric = RUNS[key]
    initial = raw["initial"]
    rid = initial["id"]
    start = initial["started"]
    rec = raw["receipt"]
    plan = rec["proposal"]
    history = rec["history"]
    require(
        raw["reviewer"] == "scripted test operator"
        and raw["scenario"] == key
        and plan["target"] == service,
        "Wrong scenario",
    )
    require(
        raw["final"]["state"] == "stopped"
        and raw["final"]["id"] == raw["incident"]["run_id"] == plan["run"] == rid,
        "Run binding",
    )
    require(
        rec["digest"] == raw["view"]["digest"]
        and raw["view"]["recommendation"] == plan
        and plan["action"] == "commerce.restore",
        "Changed proposal",
    )
    require(
        [e["state"] for e in history] == HISTORY
        and history[2]["actor"] == history[3]["actor"]
        and rec["state"] == "succeeded",
        "Approval",
    )
    verify = history[-1]["facts"]["verification"]
    require(
        verify["status"] == "verified"
        and verify["count"] == 3
        and not verify["failed_services"],
        "Recovery incomplete",
    )
    require(
        raw["incident"]["status"] == "closed"
        and raw["incident"]["id"] == plan["incident"],
        "Closure",
    )
    frames: dict[int, list[Record]] = defaultdict(list)
    for row in raw["events"]:
        require(
            row["workspace_id"] == plan["workspace"]
            and row["run_id"] == rid
            and row["environment_id"] == "commerce",
            "Scope",
        )
        at = round(
            (datetime.fromisoformat(row["occurred_at"]).timestamp() - start) * 1000
        )
        frames[at // 5000].append({**row, "ms": at % 5000})
    require(
        sorted(frames) == list(range(24)) and raw["final"]["step"] == 23,
        "Missing observation",
    )
    graph = raw["graph"]["graph"]
    scores = {s["at"]: s for s in raw["scores"][service]}
    pred = {p["at"]: p for p in raw["pred"]["items"]}
    samples = []
    for i in range(24):
        rows = frames[i]
        require(
            len({row["trace_id"] for row in rows}) == 1
            and len({row["correlation_id"] for row in rows}) == 1,
            "Broken trace",
        )

        def events(kind: str, rows: list[Record] = rows) -> list[Record]:
            return [e for e in rows if e["payload"]["type"] == kind]

        health = {e["service_id"]: e["payload"]["message"] for e in events("health")}
        spans = {e["span_id"]: e for e in events("span")}
        logs = {e["span_id"]: e for e in events("log")}
        trace = []
        for span_id, e in sorted(
            spans.items(), key=lambda t: (t[1]["ms"], t[1]["service_id"])
        ):
            p = e["payload"]
            log = logs[span_id]
            require(
                e["service_id"] == log["service_id"] and e["ms"] == log["ms"],
                "Unlinked log",
            )
            parent = p["parent_span_id"]
            trace.append(
                {
                    "service": e["service_id"],
                    "parent": spans[parent]["service_id"] if parent else None,
                    "offset": e["ms"],
                    "ms": p["duration_ms"],
                    "status": p["status"],
                    "log": log["payload"]["message"],
                    "level": log["severity"],
                    "health": health[e["service_id"]],
                }
            )
        values = {
            e["payload"]["name"]: e["payload"]["value"]
            for e in events("metric")
            if e["service_id"] == service
        }
        at = start + i * 5
        score = scores[at]
        forecast = pred[at]
        require(
            score["status"] == "scored"
            and forecast["version"] == raw["models"]["active"],
            "Model mismatch",
        )
        require(
            values["latency_mean"] == forecast["observed"][0], "Observation mismatch"
        )
        samples.append(
            {
                "latency": values["latency_mean"],
                "pressure": values[metric],
                "requests": values["request_count"],
                "errors": values["error_count"],
                **pick(score, "score", "threshold", "severity"),
                "trace": trace,
                "forecast": {
                    str(int(target) - at): v[0]
                    for target, v in forecast["forecasts"].items()
                },
                "predictionStatus": forecast["status"],
                "risk": {
                    k: pick(v, "state", "score", "threshold")
                    for k, v in forecast["risks"].items()
                },
            }
        )
    group = raw["snapshot"]["group"]
    onset = (group["opened"] - start) // 5
    check = [(s["at"] - start) // 5 for s in verify["samples"]]
    require(
        sorted(check) == [17, 18, 19] and plan["step"] == 16 and onset == 12,
        "Unexpected chronology",
    )
    require(
        raw["impact"]["origin"] == service
        and raw["report"]["snapshot"] == plan["snapshot"],
        "Snapshot mismatch",
    )
    for s in verify["samples"] + [plan["before"]]:
        frame = samples[(s["at"] - start) // 5]
        require(
            s["latency_ms"] == frame["latency"] and s["score"] == frame["score"],
            "Verification mismatch",
        )
    transitions = [
        {
            "step": onset,
            "state": "detected",
            "revision": raw["timeline"]["items"][0]["revision"],
        }
    ]
    for step, kind, state, revision in raw["changes"]:
        if kind == "transition":
            event = next(
                e for e in raw["timeline"]["items"] if e["revision"] == revision
            )
            require(event["payload"]["destination"] == state, "Transition mismatch")
            transitions.append({"step": step, "state": state, "revision": revision})
    return {
        "schema": SCHEMA,
        "key": key,
        "seed": initial["seed"],
        "pattern": initial["pattern"],
        "service": service,
        "metric": metric,
        "date": datetime.fromtimestamp(start, UTC).date().isoformat(),
        "eventCount": len(raw["events"]),
        "cadence": 5,
        "onset": onset,
        "review": plan["step"],
        "verification": sorted(check),
        "samples": samples,
        "transitions": transitions,
        "severity": raw["incident"]["severity"],
        "edges": [
            pick(x, "caller", "dependency", "declared", "samples")
            for x in graph["edges"]
        ],
        "paths": raw["impact"]["paths"],
        "ranking": [
            pick(x, "service", "score", "missing", "conflict")
            for x in group["candidates"]
        ],
        "report": report(raw, start),
        "action": {
            **pick(
                plan,
                "policy",
                "action",
                "hypothesis",
                "effect",
                "risk",
                "uncertainty",
                "rollback",
                "verification",
            ),
            "reviewer": "Synthetic reviewer",
            "digest": rec["digest"],
            "duration": history[4]["facts"]["duration_ms"],
            "history": [pick(item, "state", "revision") for item in history],
            "outcome": verify["status"],
        },
    }


NAMES = [*RUNS, "models"]
BLOCKED = re.compile(
    rb"(?i)[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}|@|://|INC-\d|bearer |supabase|[A-Z]:\\\\|private key|token|password|workspace_id|trace_id|run_id|actor_id|request_key"
)


def validate(name: str, data: bytes) -> None:
    obj = json.loads(data)
    require(
        obj["schema"] == SCHEMA and encode(obj) == data and not BLOCKED.search(data),
        "Unsafe or noncanonical projection",
    )
    if name == "models":
        require(
            obj["ledgerHash"]
            == sha((ROOT / "docs/ml/evidence/outlook/evaluation.json").read_bytes()),
            "Changed evaluation",
        )
        require(
            {r["version"] for r in obj["outlook"]} == {"outlook-1", "outlook-2"},
            "Missing comparison",
        )
        for card in [obj["detector"]["evaluation"], *obj["outlook"]]:
            digest = card["sha256"]
            require(
                re.fullmatch("[0-9a-f]{64}", digest)
                and sha((ROOT / "deploy/serving" / (digest + ".json")).read_bytes())
                == digest,
                "Model drift",
            )
        return
    service, metric = RUNS[name]
    require(
        (obj["key"], obj["service"], obj["metric"]) == (name, service, metric),
        "Wrong scenario",
    )
    require(
        (obj["onset"], obj["review"], obj["verification"], obj["cadence"])
        == (12, 16, [17, 18, 19], 5),
        "Wrong timing",
    )
    require(
        [t["state"] for t in obj["transitions"]]
        == [
            "detected",
            "acknowledged",
            "investigating",
            "mitigating",
            "resolved",
            "closed",
        ],
        "Incomplete incident",
    )
    a = obj["action"]
    require(
        a["reviewer"] == "Synthetic reviewer"
        and a["outcome"] == "verified"
        and [h["state"] for h in a["history"]] == HISTORY
        and re.fullmatch("[0-9a-f]{64}", a["digest"]),
        "Missing receipt",
    )
    require(
        obj["ranking"][0]["service"] == service
        and obj["report"]["claims"]
        and all(c["fields"] and c["title"] for c in obj["report"]["claims"]),
        "Missing evidence",
    )
    require(len(obj["samples"]) == 24, "Truncated")
    for i, s in enumerate(obj["samples"]):
        spans = {e["service"]: e for e in s["trace"]}
        require(
            len(spans) == len(s["trace"]) == 11
            and sum(e["parent"] is None for e in spans.values()) == 1
            and all(
                (e["parent"] in spans or e["parent"] is None) and e["log"]
                for e in spans.values()
            ),
            "Trace incomplete",
        )
        failed = 12 <= i <= 16
        require(
            spans[service]["health"] == ("degraded" if failed else "healthy")
            and (s["score"] >= s["threshold"]) == failed,
            "Unexpected symptom",
        )
        require(
            set(s["forecast"])
            == ({"5", "10"} if s["predictionStatus"] == "scored" else set()),
            "Missing prediction",
        )


def inventory(files: dict[str, bytes]) -> bytes:
    return encode(
        {
            "schema": SCHEMA,
            "files": {
                name: {"bytes": len(data), "sha256": sha(data)}
                for name, data in files.items()
            },
        }
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--export",
        action="store_true",
        help="Project new captures into an empty public evidence directory",
    )
    parser.add_argument(
        "--compare",
        action="store_true",
        help="Rebuild from ignored local captures and compare every byte",
    )
    args = parser.parse_args()
    if args.export or args.compare:
        files = {}
        for key in RUNS:
            d = json.loads((RAW / (key + ".json")).read_bytes())
            files[key] = encode(project(key, d))
            model = encode(models(d))
            require(
                files.setdefault("models", model) == model,
                "Inconsistent model evidence",
            )
        files = {k: files[k] for k in NAMES}
        for k, data in files.items():
            validate(k, data)
        if args.export:
            PUBLIC.mkdir(parents=True, exist_ok=True)
            require(not any(PUBLIC.iterdir()), "Refusing to replace reviewed evidence")
            for k, data in {**files, "manifest": inventory(files)}.items():
                with (PUBLIC / (k + ".json")).open("xb") as out:
                    out.write(data)
    require(
        {p.name for p in PUBLIC.iterdir() if p.is_file() and not p.is_symlink()}
        == {k + ".json" for k in [*NAMES, "manifest"]}
        and len(list(PUBLIC.iterdir())) == len(NAMES) + 1,
        "Unexpected evidence inventory",
    )
    public = {k: (PUBLIC / (k + ".json")).read_bytes() for k in NAMES}
    manifest = inventory(public)
    require(
        manifest == (PUBLIC / "manifest.json").read_bytes(), "Evidence digest mismatch"
    )
    if args.export or args.compare:
        require(public == files, "Capture mismatch")
    for k, data in public.items():
        validate(k, data)
        print(k, len(data), sha(data))
    print("manifest", sha(manifest))


if __name__ == "__main__":
    main()
