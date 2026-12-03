from scripts.freeze import changes, digest


def test_detects_changed_and_missing_files(tmp_path):
    (tmp_path / "a.py").write_text("one")
    (tmp_path / "b.py").write_text("two")
    manifest = {"files": digest(tmp_path, ("a.py", "b.py"))}
    assert changes(tmp_path, manifest) == []
    (tmp_path / "a.py").write_text("one, edited")
    (tmp_path / "b.py").unlink()
    assert sorted(changes(tmp_path, manifest)) == ["a.py: changed", "b.py: missing"]
