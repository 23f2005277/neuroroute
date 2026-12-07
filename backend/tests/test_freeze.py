from scripts.freeze import changes, digest


def test_detects_changed_and_missing_files(tmp_path):
    (tmp_path / "a.py").write_text("one")
    (tmp_path / "b.py").write_text("two")
    manifest = {"files": digest(tmp_path, ("a.py", "b.py"))}
    assert changes(tmp_path, manifest) == []
    (tmp_path / "a.py").write_text("one, edited")
    (tmp_path / "b.py").unlink()
    assert sorted(changes(tmp_path, manifest)) == ["a.py: changed", "b.py: missing"]


# ---- the unseen datasets and the git tags ----
import json
import subprocess

import pytest

from scripts import freeze


def git(path, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
                   cwd=path, check=True, capture_output=True)


def make_repo(tmp_path):
    (tmp_path / "rule.py").write_text("rule")
    (tmp_path / "unseen.json").write_text("data")
    git(tmp_path, "init", "-q")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "base")
    git(tmp_path, "tag", "rules-v1")
    git(tmp_path, "tag", "data-v1")
    return {"frozen_at": "t", "files": freeze.digest(tmp_path, ("rule.py",)),
            "data_files": freeze.digest(tmp_path, ("unseen.json",)),
            "rules_tag": "rules-v1", "data_tag": "data-v1"}


def test_clean_repo_with_tags_passes(tmp_path):
    assert freeze.all_problems(tmp_path, make_repo(tmp_path)) == []


def test_edited_dataset_is_caught_by_hash_and_by_git(tmp_path):
    manifest = make_repo(tmp_path)
    (tmp_path / "unseen.json").write_text("data, edited")
    problems = freeze.all_problems(tmp_path, manifest)
    assert "unseen.json: changed" in problems
    assert "unseen.json: differs from git tag data-v1" in problems


def test_dataset_edited_and_committed_is_still_caught(tmp_path):
    manifest = make_repo(tmp_path)
    (tmp_path / "unseen.json").write_text("data, edited")
    git(tmp_path, "commit", "-qam", "quiet edit")
    # Even if someone re-recorded the hash, the tag still holds the original.
    manifest["data_files"] = freeze.digest(tmp_path, ("unseen.json",))
    assert freeze.all_problems(tmp_path, manifest) == [
        "unseen.json: differs from git tag data-v1"]


def test_missing_tag_is_reported(tmp_path):
    manifest = make_repo(tmp_path)
    manifest["data_tag"] = "no-such-tag"
    assert any("no-such-tag not found" in p for p in freeze.all_problems(tmp_path, manifest))


def test_manifest_without_data_is_refused_only_when_data_is_required(tmp_path):
    manifest = make_repo(tmp_path)
    for key in ("data_files", "data_tag"):
        del manifest[key]
    assert freeze.all_problems(tmp_path, manifest) == []
    assert any("not covered" in p
               for p in freeze.all_problems(tmp_path, manifest, require_data=True))


def test_record_data_refuses_files_that_differ_from_the_tag(tmp_path, monkeypatch):
    manifest = make_repo(tmp_path)
    monkeypatch.setattr(freeze, "DATA_FILES", ("unseen.json",))
    recorded = freeze.record_data(tmp_path, {"frozen_at": "t", "files": manifest["files"]},
                                  "data-v1", "rules-v1")
    assert recorded["data_files"] == manifest["data_files"]
    (tmp_path / "unseen.json").write_text("changed")
    with pytest.raises(SystemExit, match="differs from git tag"):
        freeze.record_data(tmp_path, {"frozen_at": "t", "files": manifest["files"]},
                           "data-v1", "rules-v1")
