import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import mlflow
import pyarrow.dataset as ds
import pytest

from quollity import cli
from quollity.ingest import contracts
from quollity.ingest.identity import identify, log_identity
from quollity.ingest.reader import NoParquetFound, open_input

FIX = Path(__file__).parent / "fixtures" / "ingest"
CONTRACTS = FIX / "contracts"
PEOPLE = FIX / "people"


def _check(path, contract="test.people@1") -> int:
    return cli.main(["ingest", "check", str(path), "--contract", contract, "--contracts-dir", str(CONTRACTS)])


def test_partitioned_tree_streams_every_file_with_projection_and_pushdown():
    inp = open_input(PEOPLE)
    assert len(inp.files) == 2 and inp.count_rows() == 3
    assert str(inp.schema.field("state").type) == "string"  # the Hive directory became a column

    batches = list(inp.batches(columns=["id", "state"], batch_size=1))
    assert len(batches) == 3 and all(b.schema.names == ["id", "state"] for b in batches)
    assert sorted(i for b in batches for i in b.column("id").to_pylist()) == [1, 2, 3]

    act = [r for b in inp.batches(filter=ds.field("state") == "ACT") for r in b.to_pylist()]
    assert [r["name"] for r in act] == ["Cy"]


def test_a_glob_reads_the_same_rows_as_the_directory():
    inp = open_input(f"{PEOPLE}/*/*.parquet")
    assert inp.base == PEOPLE and inp.count_rows() == 3 and "state" in inp.schema.names


def test_conforming_input_passes_and_extra_columns_are_allowed(capsys):
    assert "note" in open_input(PEOPLE).schema.names  # not in the contract
    assert _check(PEOPLE) == 0
    assert "conforms to test.people@1" in capsys.readouterr().out


def test_missing_required_column_fails_and_names_it(capsys):
    assert _check(FIX / "people_missing_name.parquet") == 1
    assert "missing required column 'name' (expected string)" in capsys.readouterr().err


def test_retyped_required_column_fails_and_names_it(capsys):
    assert _check(FIX / "people_retyped_id.parquet") == 1
    assert "column 'id' is string, contract requires int64" in capsys.readouterr().err


def test_unknown_contract_and_empty_path_are_not_reported_as_a_mismatch(tmp_path, capsys):
    assert _check(PEOPLE, contract="test.nothing@9") == 2
    assert _check(tmp_path) == 2
    with pytest.raises(NoParquetFound):
        open_input(tmp_path / "*.parquet")


def test_identity_falls_back_to_a_content_hash_that_follows_the_bytes(tmp_path):
    a = identify(open_input(PEOPLE))
    assert a.kind == "content-hash" and a.hash.startswith("sha256:") and a.source == "none"
    assert (a.rows, a.nfiles) == (3, 2) and a.to_tags()["quollity.dataset.tracking"] == "none"

    copy = shutil.copytree(PEOPLE, tmp_path / "people")
    assert identify(open_input(copy)).hash == a.hash  # same bytes elsewhere, same identity
    (copy / "state=ACT" / "part-0.parquet").unlink()
    b = identify(open_input(copy))
    assert b.hash != a.hash and b.schema_fingerprint == a.schema_fingerprint and b.rows == 2


def test_identity_from_the_producers_manifest():
    ident = identify(open_input(FIX / "snapshot"))
    digest = hashlib.sha256((FIX / "snapshot" / "manifest.json").read_bytes()).hexdigest()
    assert ident.kind == "manifest" and ident.hash == f"sha256:{digest}"
    assert ident.source.endswith("snapshot/manifest.json") and ident.rows == 2


def test_identity_from_a_sidecar_wins_over_a_manifest(tmp_path):
    snap = shutil.copytree(FIX / "snapshot", tmp_path / "snapshot")
    (tmp_path / "snapshot.dvc").write_text("outs:\n- md5: 0123456789abcdef0123456789abcdef.dir\n  nfiles: 2\n  hash: md5\n  path: snapshot\n")
    ident = identify(open_input(snap / "entities.parquet"))
    assert ident.kind == "dvc" and ident.hash == "0123456789abcdef0123456789abcdef.dir"
    assert ident.source == str(tmp_path / "snapshot.dvc")
    assert ident.to_tags()["quollity.dataset.dvc_file"] == ident.source


def test_identity_from_a_sidecar_in_a_dvc_repo_outside_this_one(tmp_path):
    """A real `dvc init` + `dvc add` in another directory; we are never inside that repo."""
    repo = tmp_path / "other-repo"
    shutil.copytree(PEOPLE, repo / "data" / "people")
    dvc = [sys.executable, "-m", "dvc"]
    for cmd in (["init", "--no-scm", "-q"], ["config", "core.analytics", "false"], ["add", "-q", "data/people"]):
        subprocess.run([*dvc, *cmd], cwd=repo, check=True, capture_output=True, text=True)
    sidecar = repo / "data" / "people.dvc"
    assert sidecar.is_file()
    assert not Path.cwd().resolve().is_relative_to(repo.resolve())

    ident = identify(open_input(repo / "data" / "people"))
    assert ident.kind == "dvc" and ident.source == str(sidecar)
    assert ident.hash.endswith(".dir") and ident.hash in sidecar.read_text()
    assert (ident.rows, ident.nfiles) == (3, 2)


def test_inspect_prints_schema_rows_identity_and_matching_contracts(capsys):
    assert cli.main(["ingest", "inspect", str(PEOPLE), "--contracts-dir", str(CONTRACTS)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["rows"] == 3 and out["files"] == 2 and out["schema"]["id"] == "int64"
    assert out["identity"]["kind"] == "content-hash" and out["contracts_matched"] == ["test.people@1"]

    assert cli.main(["ingest", "inspect", str(FIX / "people_retyped_id.parquet"), "--contracts-dir", str(CONTRACTS)]) == 0
    assert json.loads(capsys.readouterr().out)["contracts_matched"] == []


def test_a_contract_whose_key_is_not_a_required_column_is_rejected(tmp_path):
    (tmp_path / "bad@1.yaml").write_text("name: bad\nversion: 1\nproducer: t\nkeys: [abn]\ncolumns: {id: int64}\n")
    with pytest.raises(contracts.ContractError, match="abn"):
        contracts.load("bad@1", tmp_path)


def test_identity_is_logged_to_mlflow_as_an_input_and_tags(tmp_path, monkeypatch):
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path / 'mlflow.db'}")
    mlflow.set_tracking_uri(f"sqlite:///{tmp_path / 'mlflow.db'}")
    # Earlier tests leave their experiment id active; it does not exist in this database.
    mlflow.set_experiment("ingest-fixture")
    ident = identify(open_input(FIX / "snapshot"))
    with mlflow.start_run() as run:
        log_identity(ident, role="register")
    got = mlflow.get_run(run.info.run_id)
    assert got.data.tags["quollity.register.hash"] == ident.hash
    assert got.data.tags["quollity.register.identity"] == "manifest"
    assert got.data.tags["quollity.register.rows"] == "2"
    (logged,) = got.inputs.dataset_inputs
    assert logged.dataset.source_type == "parquet"
    assert json.loads(logged.dataset.source)["schema_fingerprint"] == ident.schema_fingerprint
