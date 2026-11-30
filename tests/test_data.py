from pathlib import Path

import pytest

from quollity import data

SIDECAR = "outs:\n- md5: 0123456789abcdef0123456789abcdef.dir\n  size: 42\n  nfiles: 2\n  hash: md5\n  path: sample\n"


def test_resolve_file_inside_tracked_directory(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "sample.dvc").write_text(SIDECAR)
    rev = data.resolve("data/sample/train.jsonl")
    assert rev.hash.endswith(".dir") and rev.within == "train.jsonl" and rev.name == "sample"
    assert rev.to_tags()["quollity.dataset.dvc_file"] == "data/sample.dvc"


def test_untracked_path_raises_unless_allowed(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    f = tmp_path / "loose.jsonl"
    f.write_text("{}\n")
    with pytest.raises(data.NotDvcTracked):
        data.resolve(f)
    ident = data.resolve_or_hash(f, allow_untracked=True)
    assert ident.to_tags()["quollity.dataset.tracking"] == "none"
    assert ident.to_tags()["quollity.dataset.hash"].startswith("sha256:")
