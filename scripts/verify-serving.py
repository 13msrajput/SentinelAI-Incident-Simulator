"""Install only the three reviewed data releases on a fresh checkout. Never train."""

import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "backend"))

from app.detection import artifact
from app.prediction import registry


def main() -> None:
    book = registry.ledger()
    if not book or {c.version for c in book.releases} != {
        registry.DEFAULT,
        registry.CANDIDATE,
    }:
        raise SystemExit("Invalid prediction release manifest")
    pin = artifact.Evaluation.model_validate_json(artifact.PIN.read_bytes())
    source = root / "deploy" / "serving"
    names = {
        digest + ".json" for digest in [pin.sha256, *(c.sha256 for c in book.releases)]
    }
    if {p.name for p in source.iterdir()} != names or any(
        p.is_symlink() for p in source.iterdir()
    ):
        raise SystemExit("Unexpected serving bundle inventory")
    model = artifact.load_checked(source / (pin.sha256 + ".json"), pin.sha256)
    if model.dataset_sha256 != pin.dataset_sha256:
        raise SystemExit("Invalid detection dataset")
    for card in book.releases:
        registry.checked(source / (card.sha256 + ".json"), card, book.dataset_sha256)
    artifact.DIRECTORY.mkdir(parents=True, exist_ok=True)
    for name in sorted(names):
        dest = artifact.DIRECTORY / name
        raw = (source / name).read_bytes()
        if not dest.exists():
            with dest.open("xb") as f:
                f.write(raw)
        if dest.is_symlink() or dest.read_bytes() != raw:
            raise SystemExit("Installed release differs from reviewed bytes")
    if artifact.active() is None or any(
        registry.load(c.version) is None for c in book.releases
    ):
        raise SystemExit("Serving validation failed")
    print("Verified the detector, outlook-1 and outlook-2")


if __name__ == "__main__":
    main()
