"""`quollity bundle` (decision 42): the run's evidence as files, and a check that needs only the files."""

import json
from pathlib import Path

import mlflow
import pytest

from quollity import bundle, cli
from tests.fixtures import record as fixture


@pytest.fixture(scope="module")
def ids(tmp_path_factory):
    return fixture.seed(tmp_path_factory.mktemp("record"))


@pytest.fixture
def exported(ids, tmp_path: Path) -> Path:
    return bundle.export(ids["eval_q8"], tmp_path / "b")


def test_export_holds_the_record_and_verifies(ids, exported: Path):
    assert bundle.verify(exported) == []
    man = json.loads((exported / "manifest.json").read_text())
    assert man["run"]["run_id"] == ids["eval_q8"] and man["results"] == {"result-v1.json": 1, "result-v2.json": 2}
    assert man["pack"] == "mcp-tool-use@2" and man["adapter"] == "inspect-ai@1" and man["not_exported"] == ["traces"]
    v1 = json.loads((exported / "result-v1.json").read_text())
    lines = [json.loads(x) for x in (exported / "samples.jsonl").read_text().splitlines()]
    assert len(lines) == len(v1["samples"]) == man["samples"]["count"] and "outcome" in lines[0]  # v2 samples
    assert (exported / "artifacts" / "evaluation" / "result-v1.json").read_bytes() == (exported / "result-v1.json").read_bytes()


def test_lineage_walks_from_the_model_under_test_to_its_base(ids, exported: Path):
    models = json.loads((exported / "lineage.json").read_text())["models"]
    assert [m["model_id"] for m in models] == [ids["quant_Q8_0"], ids["adapter"], ids["base"]]
    assert [m["kind"] for m in models] == ["quantised", "finetuned", "base"] and models[-1]["parent"] is None


def test_same_run_exports_to_the_same_bytes(ids, exported: Path, tmp_path: Path):
    again = bundle.export(ids["eval_q8"], tmp_path / "again")
    assert (again / "checksums.json").read_text() == (exported / "checksums.json").read_text()


def test_verify_reports_changed_missing_and_added_files(exported: Path):
    (exported / "result-v1.json").write_text("{}")
    (exported / "samples.jsonl").unlink()
    (exported / "extra.txt").write_text("x")
    assert bundle.verify(exported) == ["missing: samples.jsonl", "added: extra.txt", "changed: result-v1.json"]


def test_verify_refuses_a_checksum_path_that_leaves_the_bundle(exported: Path):
    sums = json.loads((exported / "checksums.json").read_text())
    (exported / "checksums.json").write_text(json.dumps({**sums, "../outside": "0" * 64}))
    assert bundle.verify(exported) == ["unsafe path in checksums.json: ../outside"]


def test_verify_reports_a_symlink_and_does_not_read_through_it(exported: Path, tmp_path: Path):
    """A link is how a bundle from elsewhere could make verify read a file outside it, and pass."""
    outside = tmp_path / "outside.json"
    outside.write_bytes((exported / "lineage.json").read_bytes())
    (exported / "lineage.json").unlink()
    (exported / "lineage.json").symlink_to(outside)  # same bytes, so a reader that followed it would say ok
    (exported / "artifacts" / "elsewhere").symlink_to(tmp_path, target_is_directory=True)
    assert bundle.verify(exported) == ["symlink: artifacts/elsewhere", "symlink: lineage.json", "missing: lineage.json"]


@pytest.mark.parametrize("text", ["not json", "[]", '{"manifest.json": 1}'])
def test_verify_reports_a_checksum_file_it_cannot_read(exported: Path, text: str):
    (exported / "checksums.json").write_text(text)
    assert bundle.verify(exported) == ["unreadable: checksums.json"]


def test_export_that_fails_part_way_leaves_nothing(ids, tmp_path: Path, monkeypatch):
    def broken(model_id):
        raise RuntimeError("lineage")

    monkeypatch.setattr(bundle, "lineage", broken)
    (tmp_path / "empty").mkdir()
    for out, left in ((tmp_path / "new", False), (tmp_path / "empty", True)):
        with pytest.raises(RuntimeError, match="lineage"):
            bundle.export(ids["eval_q8"], out)
        assert out.exists() is left and not (left and any(out.iterdir()))
    with pytest.raises(Exception):  # noqa: B017 - whatever MLflow raises for a run it does not have
        bundle.export("0" * 32, tmp_path / "unknown")
    assert not (tmp_path / "unknown").exists()


def test_verify_without_a_checksum_file_is_a_failure_not_a_pass(tmp_path: Path):
    assert bundle.verify(tmp_path) == ["missing: checksums.json"]


def test_export_refuses_a_non_empty_directory_and_a_run_without_a_contract(ids, tmp_path: Path):
    (tmp_path / "keep.txt").write_text("mine")
    with pytest.raises(FileExistsError):
        bundle.export(ids["eval_q8"], tmp_path)
    assert (tmp_path / "keep.txt").read_text() == "mine"
    with pytest.raises(ValueError, match="no result contract"):
        bundle.export(ids["train_run"], tmp_path / "t")
    assert not (tmp_path / "t").exists()


def test_cli_exit_status_follows_verify(ids, exported: Path, monkeypatch, capsys):
    monkeypatch.setenv("MLFLOW_TRACKING_URI", mlflow.get_tracking_uri())
    assert cli.main(["bundle", "verify", str(exported)]) == 0
    (exported / "lineage.json").write_text("{}")
    assert cli.main(["bundle", "verify", str(exported)]) == 1
    assert "changed: lineage.json" in capsys.readouterr().out
