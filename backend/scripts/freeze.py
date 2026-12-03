"""Record, then check, that the rules were not changed after you froze them.

Freeze (once, after the last calibration rerun, BEFORE the unseen test set is run):
    python -m scripts.freeze --write
Check (before every unseen-set run, and before submitting):
    python -m scripts.freeze

The manifest (FROZEN.json at the repo root) holds a SHA-256 of every file that
decides an answer: the prompts, the verifier, the gate, the salvage rule, the
model settings and the calibration table. Commit it and tag the commit:
    git add FROZEN.json data/calibration.json
    git commit -m "Freeze rules before the unseen test"
    git tag rules-frozen-v1
"""
import argparse
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

from app.config import ROOT

FROZEN_FILES = (
    "backend/app/llm/prompts.py",
    "backend/app/llm/salvage.py",
    "backend/app/verifiers/checks.py",
    "backend/app/verifiers/safe_expr.py",
    "backend/app/router/gate.py",
    "backend/app/router/graph.py",
    "backend/app/scoring.py",
    "backend/app/config.py",
    "data/calibration.json",
)
MANIFEST = "FROZEN.json"


def digest(root: Path, files=FROZEN_FILES) -> dict:
    out = {}
    for name in files:
        path = root / name
        out[name] = hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None
    return out


def changes(root: Path, manifest: dict) -> list[str]:
    now = digest(root, tuple(manifest["files"]))
    return [f"{name}: {'missing' if now[name] is None else 'changed'}"
            for name, old in manifest["files"].items() if now[name] != old]


def _commit(root: Path) -> str:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, check=True,
                              capture_output=True, text=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def require_frozen() -> None:
    """Stop unless the rules match the recorded freeze. Called before any use of
    the unseen set, because results are only unseen if nothing changed first."""
    path = ROOT / MANIFEST
    if not path.exists():
        raise SystemExit("The unseen set needs a freeze first: python -m scripts.freeze --write")
    problems = changes(ROOT, json.loads(path.read_text()))
    if problems:
        raise SystemExit("Refusing to use the unseen set: rules changed since the freeze.\n  "
                         + "\n  ".join(problems) + "\nRun python -m scripts.freeze for details.")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true", help="record the current files")
    args = parser.parse_args()
    path = ROOT / MANIFEST
    if args.write:
        files = digest(ROOT)
        missing = [n for n, h in files.items() if h is None]
        if missing:
            raise SystemExit(f"Cannot freeze, missing: {', '.join(missing)}. "
                             "Run scripts.build_calibration first.")
        path.write_text(json.dumps({
            "frozen_at": time.strftime("%Y-%m-%d %H:%M %Z"),
            "git_commit_when_frozen": _commit(ROOT), "files": files}, indent=2) + "\n")
        print(f"Wrote {path}. Now commit it and tag the commit (see --help).")
        return
    if not path.exists():
        raise SystemExit("Nothing is frozen yet. Run: python -m scripts.freeze --write")
    manifest = json.loads(path.read_text())
    problems = changes(ROOT, manifest)
    if problems:
        print("NOT FROZEN. Changed since " + manifest["frozen_at"] + ":")
        print("\n".join("  " + p for p in problems))
        print("Results from the unseen set cannot be called unseen if rules changed after seeing them.")
        sys.exit(1)
    print(f"OK: {len(manifest['files'])} files match the freeze from {manifest['frozen_at']} "
          f"(commit {manifest['git_commit_when_frozen'][:8]}).")


if __name__ == "__main__":
    main()
