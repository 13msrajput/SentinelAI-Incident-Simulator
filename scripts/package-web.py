"""Create a new, local-only Vercel directory from the hosted Vite build."""

import os
import re
import shutil
import subprocess
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]


def package() -> Path:
    api = os.environ.get("VITE_API_BASE", "")
    issuer = os.environ.get("AUTH_ISSUER", "")
    if not re.fullmatch(r"https://[a-z0-9][a-z0-9-]*\.onrender\.com/api/v1", api):
        raise ValueError("Missing or invalid release API")
    if not re.fullmatch(r"https://[a-z0-9]{20}\.supabase\.co/auth/v1", issuer):
        raise ValueError("Missing or invalid identity project")
    dest = ROOT / ".local" / ("static-" + uuid4().hex)
    dest.mkdir(parents=True)
    web = ROOT / "frontend"
    subprocess.run(
        [
            "npm.cmd" if os.name == "nt" else "npm",
            "run",
            "build",
            "--",
            "--outDir",
            str(dest),
        ],
        cwd=web,
        check=True,
        env={
            k: v
            for k, v in os.environ.items()
            if not k.startswith("VITE_") or k == "VITE_API_BASE"
        },
    )
    files = [item for item in dest.rglob("*") if not item.is_dir()]
    for path in files:
        name = path.relative_to(dest).as_posix()
        if path.is_symlink() or not re.fullmatch(
            r"index\.html|assets/[\w.-]+\.(?:js|css|woff2)|"
            r"licenses/(?:dependencies\.md|Inter\.txt|JetBrains-Mono\.txt)",
            name,
        ):
            raise ValueError("Unexpected static asset")
    html = (dest / "index.html").read_text(encoding="utf-8")
    if not all(value in html for value in ("connect-src", api[:-7], issuer[:-8])):
        raise ValueError("Build policy is missing an endpoint")
    if not any(api.encode() in f.read_bytes() for f in files if f.suffix == ".js"):
        raise ValueError("Missing API in build")
    shutil.copyfile(web / "vercel.json", dest / "vercel.json")
    digest = sha256()
    for path in sorted([*files, dest / "vercel.json"]):
        digest.update(path.relative_to(dest).as_posix().encode() + b"\0")
        digest.update(sha256(path.read_bytes()).digest())
    print("Static inventory", len(files) + 1, digest.hexdigest())
    return dest


if __name__ == "__main__":
    print(package())
