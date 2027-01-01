"""Check local documentation, the probe contract and public evidence without a Git checkout."""

import argparse
import hashlib
import json
import re
import runpy
import subprocess
import sys
from datetime import date
from math import isfinite
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]


def require(ok: bool, message: str) -> None:
    if not ok:
        raise ValueError(message)


def headings(file: Path) -> set[str]:
    titles = re.findall(r"^#+ (.+)$", file.read_text(encoding="utf-8"), re.MULTILINE)
    return {re.sub(r"[^\w -]", "", t.lower()).replace(" ", "-") for t in titles}


def check_links() -> int:
    total = 0
    pages = [
        *ROOT.glob("*.md"),
        *(ROOT / "docs").rglob("*.md"),
        *(ROOT / ".github").rglob("*.md"),
    ]
    for page in pages:
        data = page.read_text(encoding="utf-8")
        require(data.count(chr(96) * 3) % 2 == 0, f"Unpaired fence in {page.name}")
        for link in re.findall(r"\]\(([^)]+)\)", data):
            url = urlsplit(link)
            if url.scheme in {"http", "https"}:
                continue
            target = (page.parent / unquote(url.path)).resolve() if url.path else page
            require(
                target.is_relative_to(ROOT) and target.exists(),
                f"Missing target in {page.name} {link}",
            )
            if url.fragment and target.suffix == ".md":
                require(
                    unquote(url.fragment) in headings(target),
                    f"Missing section in {page.name} {link}",
                )
            total += 1
    return total


def check_probes() -> None:
    spec = json.loads((ROOT / "docs/architecture/health.openapi.json").read_bytes())
    expected = {"/api/v1/health": {"200"}, "/api/v1/ready": {"200", "503"}}
    require(set(spec["paths"]) == set(expected), "Probe paths changed")
    for path, codes in expected.items():
        require(set(spec["paths"][path]["get"]["responses"]) == codes, path)
    for reference in re.findall(r'"\$ref": "(#[^"]+)"', json.dumps(spec)):
        node = spec
        for part in reference.removeprefix("#/").split("/"):
            node = node[part]


def check_releases() -> None:
    folder = ROOT / "deploy/serving"
    detection = json.loads((ROOT / "backend/app/detection/release.json").read_bytes())
    prediction = json.loads(
        (ROOT / "docs/ml/evidence/outlook/evaluation.json").read_bytes()
    )
    expected = {detection["sha256"], *(r["sha256"] for r in prediction["releases"])}
    require(len(expected) == 3, "Release count changed")
    require(
        {p.name for p in folder.iterdir()} == {k + ".json" for k in expected},
        "Release set",
    )
    for f in folder.iterdir():
        require(
            not f.is_symlink() and hashlib.sha256(f.read_bytes()).hexdigest() == f.stem,
            f.name,
        )


def check_fresh_replay() -> None:
    """Validate the original manifest first. Never write back a new recording."""
    exporter = ROOT / "scripts/export-replay.py"
    subprocess.run([sys.executable, str(exporter)], cwd=ROOT, check=True)
    tools = runpy.run_path(str(exporter))
    public = tools["PUBLIC"]
    for scenario in tools["RUNS"]:
        filename = scenario + ".json"
        raw = json.loads((tools["RAW"] / filename).read_bytes())
        fresh = tools["project"](scenario, raw)
        tools["validate"](scenario, tools["encode"](fresh))
        require(
            tools["encode"](tools["models"](raw))
            == (public / "models.json").read_bytes(),
            "Different model ledger",
        )
        saved = json.loads((public / filename).read_bytes())
        differences = []
        for label, record in (("saved", saved), ("fresh", fresh)):
            date.fromisoformat(record["date"])
            action = record["action"]
            elapsed = action["duration"]
            require(
                type(elapsed) in (int, float) and isfinite(elapsed) and elapsed >= 0,
                f"Invalid duration in {label} {scenario}",
            )
            require(
                bool(re.fullmatch("[0-9a-f]{64}", action["digest"])), "Invalid digest"
            )
        for key in ("digest", "duration"):
            if fresh["action"].pop(key) != saved["action"].pop(key):
                differences.append("action." + key)
        if saved.pop("date") != fresh.pop("date"):
            differences.append("date")
        require(
            tools["encode"](fresh) == tools["encode"](saved),
            f"Different replay content in {scenario}",
        )
        print(scenario, "matched. Run-specific differences", differences)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--fresh-replay", action="store_true", help="Compare new local captures"
    )
    args = parser.parse_args()
    check_probes()
    check_releases()
    print(
        check_links(),
        "local links checked, probe contract and three release digests verified",
    )
    if args.fresh_replay:
        check_fresh_replay()
