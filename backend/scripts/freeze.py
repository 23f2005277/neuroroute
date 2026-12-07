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

It also hashes the unseen datasets (questions, answer key, grouping) and checks them,
and the rules, against git tags: the tag must exist, be an ancestor of HEAD, and the
files in the working tree must be identical to the tagged commit. Record the datasets once:
    python -m scripts.freeze --record-data unseen-set-v1
(refused unless the files already equal what that tag holds). Remember `git push --tags`:
tags are not pushed by default.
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
# The held-out set. Changing any of these after seeing results voids "unseen".
DATA_FILES = (
    "data/unseen_questions.jsonl",
    "data/unseen_answers.jsonl",
    "data/unseen_groups.json",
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


def data_changes(root: Path, manifest: dict) -> list[str]:
    """Files of the unseen set that differ from the recorded hashes (none if not recorded)."""
    recorded = manifest.get("data_files") or {}
    now = digest(root, tuple(recorded))
    return [f"{name}: {'missing' if now[name] is None else 'changed'}"
            for name, old in recorded.items() if now[name] != old]


def _git(root: Path, *args: str):
    """(exit code, stdout), or None when git cannot be run."""
    try:
        done = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)
    except OSError:
        return None
    return done.returncode, done.stdout.strip()


def git_problems(root: Path, manifest: dict) -> list[str]:
    """Check the rules and the unseen set against their git tags. Only runs for the
    tags the manifest names, so a manifest without tags is checked by hashes alone."""
    out = []
    for tag, files in ((manifest.get("rules_tag"), tuple(manifest["files"])),
                       (manifest.get("data_tag"), tuple(manifest.get("data_files") or {}))):
        if not tag:
            continue
        found = _git(root, "rev-parse", "-q", "--verify", f"refs/tags/{tag}^{{commit}}")
        if found is None:
            out.append(f"git is not available, so tag {tag} could not be checked")
            continue
        if found[0] != 0:
            out.append(f"git tag {tag} not found (create it on the commit that holds these "
                       "files, before the run)")
            continue
        if _git(root, "merge-base", "--is-ancestor", tag, "HEAD")[0] != 0:
            out.append(f"git tag {tag} is not an ancestor of HEAD")
        diff = _git(root, "diff", "--name-only", tag, "--", *files)
        if diff[0] != 0:
            out.append(f"could not compare with git tag {tag}")
        out += [f"{name}: differs from git tag {tag}" for name in diff[1].splitlines()]
    return out


def all_problems(root: Path, manifest: dict, require_data: bool = False) -> list[str]:
    problems = changes(root, manifest) + data_changes(root, manifest)
    if require_data and not manifest.get("data_files"):
        problems.append("the unseen datasets are not covered by the freeze "
                        "(run: python -m scripts.freeze --record-data unseen-set-v1)")
    return problems + git_problems(root, manifest)


def _commit(root: Path) -> str:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, check=True,
                              capture_output=True, text=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def require_frozen(require_data: bool = False) -> None:
    """Stop unless the rules (and, when recorded, the unseen datasets and git tags) match
    the recorded freeze. Called before any use of the unseen set, because results are only
    unseen if nothing changed first. require_data=True also refuses a manifest that does
    not cover the datasets."""
    path = ROOT / MANIFEST
    if not path.exists():
        raise SystemExit("The unseen set needs a freeze first: python -m scripts.freeze --write")
    problems = all_problems(ROOT, json.loads(path.read_text()), require_data)
    if problems:
        raise SystemExit("Refusing to use the unseen set: rules changed since the freeze "
                         "(or the unseen data or its git tags did).\n  " + "\n  ".join(problems)
                         + "\nRun python -m scripts.freeze for details.")


def record_data(root: Path, manifest: dict, data_tag: str, rules_tag: str) -> dict:
    """Add the unseen-set hashes and tag names to the manifest. Refuses unless the files
    already equal what the data tag holds, so the record cannot describe edited files."""
    hashes = digest(root, DATA_FILES)
    missing = [n for n, h in hashes.items() if h is None]
    if missing:
        raise SystemExit(f"Cannot record, missing: {', '.join(missing)}")
    trial = {**manifest, "data_files": hashes, "data_tag": data_tag, "rules_tag": rules_tag}
    problems = git_problems(root, trial)
    if problems:
        raise SystemExit("Cannot record the datasets:\n  " + "\n  ".join(problems))
    return {**trial, "data_recorded_at": time.strftime("%Y-%m-%d %H:%M %Z"),
            "data_note": f"hashes equal the files at git tag {data_tag}; the tag, not this "
                         "timestamp, is the evidence that they were fixed before the run"}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true", help="record the current files")
    parser.add_argument("--record-data", metavar="TAG",
                        help="also record the unseen datasets, which must equal git tag TAG")
    parser.add_argument("--rules-tag", default="rules-frozen-v1",
                        help="git tag of the commit that froze the rules")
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
    if args.record_data:
        problems = changes(ROOT, manifest)
        if problems:
            raise SystemExit("Rules differ from the freeze, not recording:\n  " + "\n  ".join(problems))
        path.write_text(json.dumps(record_data(ROOT, manifest, args.record_data,
                                               args.rules_tag), indent=2) + "\n")
        print(f"Recorded {len(DATA_FILES)} unseen-set files against tag {args.record_data}. "
              "Commit FROZEN.json.")
        return
    problems = all_problems(ROOT, manifest)
    if problems:
        print("NOT FROZEN. Changed since " + manifest["frozen_at"] + ":")
        print("\n".join("  " + p for p in problems))
        print("Results from the unseen set cannot be called unseen if rules or data changed after seeing them.")
        sys.exit(1)
    extra = ""
    if manifest.get("data_files"):
        extra = (f", {len(manifest['data_files'])} unseen-set files, tags "
                 f"{manifest.get('rules_tag')} and {manifest.get('data_tag')} verified")
    else:
        print("WARNING: the unseen datasets are not covered by this freeze "
              "(python -m scripts.freeze --record-data unseen-set-v1).")
    print(f"OK: {len(manifest['files'])} rule files{extra} match the freeze from "
          f"{manifest['frozen_at']} (commit {manifest['git_commit_when_frozen'][:8]}).")


if __name__ == "__main__":
    main()
