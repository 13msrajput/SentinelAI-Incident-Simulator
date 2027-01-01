"""Verify the exact Docker input inventory and (optionally) an exported final filesystem."""

import io
import json
import subprocess
import sys
import tarfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
if (root / ".git").exists():
    paths = subprocess.check_output(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=root,
    ).decode().split("\0")
else:
    paths = [
        item.relative_to(root).as_posix()
        for folder in ("backend/app", "backend/migrations", "deploy/serving")
        for item in (root / folder).rglob("*")
        if item.is_file()
    ]
expected = {
    "backend/alembic.ini",
    "backend/requirements/hosted-linux-py312.txt",
    "backend/app/detection/release.json",
    "docs/ml/evidence/outlook/evaluation.json",
    "deploy/entry.py",
    "deploy/001_access.sql",
    "scripts/verify-serving.py",
}
expected.update(
    p
    for p in paths
    if p.startswith(("backend/app/", "backend/migrations/"))
    and p.endswith((".py", ".mako"))
)
expected.update(
    p for p in paths if p.startswith("deploy/serving/") and p.endswith(".json")
)
rules = (root / ".dockerignore").read_text().splitlines()
if rules[0] != "**" or sorted(rules[1:]) != sorted("!" + name for name in expected):
    raise SystemExit("Unexpected Docker context. Review the exact allowlist.")
if any(
    (root / p).is_symlink()
    or not (root / p).is_file()
    or (root / p).resolve() != root / p
    for p in expected
):
    raise SystemExit("Missing or indirect Docker input")
if list(root.glob("Dockerfile.dockerignore")):
    raise SystemExit("Dockerfile ignore override")
print(len(expected), "explicit context inputs")

if len(sys.argv) > 1:
    files = {}
    for path in expected:
        if (
            path.startswith(("backend/app/", "backend/migrations/", "docs/"))
            or path == "backend/alembic.ini"
        ):
            files["srv/" + path] = root / path
        elif path.startswith("deploy/serving/"):
            files["srv/ml/artifacts/" + Path(path).name] = root / path
        elif path.startswith("deploy/"):
            files["srv/backend/" + Path(path).name] = root / path
    with tarfile.open(sys.argv[1]) as image:
        (manifest,) = json.load(image.extractfile("manifest.json"))
        config = json.load(image.extractfile(manifest["Config"]))["config"]
        assert config["User"] == "10001:10001"
        assert not any(
            k.split("=")[0] in {"AUTH_ISSUER", "AUTH_PUBLISHABLE_KEY", "DATABASE_URL"}
            for k in config["Env"]
        )
        found = set()
        for layer in manifest["Layers"]:
            with tarfile.open(
                fileobj=io.BytesIO(image.extractfile(layer).read())
            ) as archive:
                for entry in archive:
                    name = entry.name.removeprefix("./")
                    if entry.isdir():
                        continue
                    if Path(name).name == ".env" or name.endswith(
                        (
                            ".db",
                            ".sqlite",
                            ".sqlite3",
                            ".gguf",
                            ".mp4",
                            ".webm",
                            ".pfx",
                            ".pkl",
                        )
                    ):
                        raise SystemExit("Forbidden file in image")
                    if name.startswith("srv/"):
                        assert name in files and entry.isfile(), name
                        assert (
                            archive.extractfile(entry).read()
                            == files[name].read_bytes()
                        ), name
                        found.add(name)
        assert found == files.keys()
        print(
            len(found),
            "runtime files matched byte for byte across",
            len(manifest["Layers"]),
            "layers",
        )
