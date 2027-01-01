"""Offline negative checks for the reviewed portfolio export."""

import json
import runpy
from pathlib import Path

export = runpy.run_path(str(Path(__file__).with_name("export-replay.py")))
public = export["PUBLIC"]
encode = export["encode"]
validate = export["validate"]


def verify() -> None:
    files = {n: (public / (n + ".json")).read_bytes() for n in export["NAMES"]}
    manifest = (public / "manifest.json").read_bytes()
    for key in export["RUNS"]:
        validate(key, files[key])
        if export["inventory"]({**files, key: files[key] + b" "}) == manifest:
            raise ValueError("Undetected byte change")
        for test in (
            "scope",
            "approval",
            "recovery",
            "citation",
            "span",
            "onset",
            "tail",
        ):
            scenario = json.loads(files[key])
            match test:
                case "scope":
                    scenario["action"]["reviewer"] = "operator@invalid.example"
                case "approval":
                    scenario["action"]["history"].pop(2)
                case "recovery":
                    scenario["verification"].pop()
                case "citation":
                    scenario["report"]["claims"][0]["fields"] = {}
                case "span":
                    scenario["samples"][0]["trace"].pop()
                case "onset":
                    scenario["samples"][12]["score"] = 0
                case "tail":
                    scenario["samples"].pop()
            try:
                validate(key, encode(scenario))
            except ValueError:
                continue
            raise ValueError(f"Accepted invalid {test}")
        print(key, "rejected eight invalid variants")


if __name__ == "__main__":
    verify()
