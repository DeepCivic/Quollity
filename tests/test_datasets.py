"""`quollity data list` and the surface's /api/datasets: the same listing, read-only."""

import json

import pytest

from quollity import datasets as D
from quollity.cli import main
from tests.fixtures import record


def test_sidecars_are_listed_with_kind_and_presence(tmp_path):
    rows = {r["name"]: r for r in D.sidecars(record.write_data(tmp_path / "data"))}
    assert set(rows) == {"fixture-sft", "fixture-unused", "fixture-broken"}
    sft = rows["fixture-sft"]
    assert sft["kind"] == "sft" and sft["hash"] == record.TRAIN_HASH and sft["nfiles"] == 2 and sft["in_checkout"] is True
    assert rows["fixture-unused"]["kind"] == "datasets" and rows["fixture-unused"]["in_checkout"] is False
    # An unreadable sidecar is listed with why, not hidden and not given a hash.
    assert rows["fixture-broken"]["hash"] is None and "no outs" in rows["fixture-broken"]["error"]


def test_no_data_dir_is_an_empty_list_not_an_error(tmp_path):
    assert D.sidecars(tmp_path / "absent") == []


def test_hidden_directories_are_skipped(tmp_path):
    (tmp_path / ".cache").mkdir()
    (tmp_path / ".cache" / "x.dvc").write_text("outs:\n- md5: " + "c" * 32 + "\n")
    assert D.sidecars(tmp_path) == []


def test_a_malformed_contract_is_listed_with_why(tmp_path):
    (tmp_path / "good@1.yaml").write_text("name: good\nversion: 1\nproducer: p\nkeys: [a]\ncolumns: {a: string}\n")
    (tmp_path / "bad@1.yaml").write_text("name: bad\nversion: 1\n")
    rows = {r["ref"]: r for r in D.contracts(tmp_path)}
    assert rows["good@1"]["error"] is None and rows["good@1"]["columns"] == {"a": "string"}
    assert "malformed" in rows["bad@1"]["error"]


def test_the_shipped_contracts_all_read():
    rows = D.contracts()
    assert rows and all(r["error"] is None for r in rows)


def test_remote_without_a_dvc_config_says_so(tmp_path):
    assert D.remote(tmp_path)["error"] == "no .dvc/config" and D.remote(None)["name"] is None


@pytest.mark.parametrize(("url", "shown"), [
    # A made-up password the test must see removed; there is no such host.
    ("https://alice:hunter2@store.example/dvc", "https://store.example/dvc"),  # pragma: allowlist secret
    ("ssh://alice@box.example:2222/srv/dvc", "ssh://box.example:2222/srv/dvc"),
    ("s3://bucket/dvc", "s3://bucket/dvc"),
])
def test_remote_url_never_carries_a_password(tmp_path, url, shown):
    # Read through DVC's own config parser, as the page does, not just the helper.
    (tmp_path / ".dvc").mkdir()
    (tmp_path / ".dvc" / "config").write_text(f"[core]\n    remote = team\n['remote \"team\"']\n    url = {url}\n")
    got = D.remote(tmp_path)
    assert got["error"] is None and got["url"] == shown and "hunter2" not in json.dumps(got)


@pytest.fixture(scope="module")
def seeded(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("record")
    mp = pytest.MonkeyPatch()
    mp.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp / 'mlflow.db'}")
    ids = record.seed(tmp)
    yield ids, tmp
    mp.undo()


def test_runs_are_joined_on_the_sidecar_hash(seeded):
    ids, tmp = seeded
    rows = {r["name"]: r for r in D.listing(tmp / "data")["datasets"]}
    assert [r["run_id"] for r in rows["fixture-sft"]["runs"]] == [ids["train_run"]]
    assert rows["fixture-unused"]["runs"] == [] and rows["fixture-broken"]["runs"] == []


def test_without_runs_is_not_looked_up_rather_than_none_found(seeded):
    _, tmp = seeded
    assert all(r["runs"] is None for r in D.listing(tmp / "data", with_runs=False)["datasets"])


def test_cli_prints_the_listing(seeded, capsys):
    _, tmp = seeded
    assert main(["data", "list", "--data-dir", str(tmp / "data"), "--no-runs"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert {r["name"] for r in out["datasets"]} == {"fixture-sft", "fixture-unused", "fixture-broken"} and out["contracts"]


def test_surface_serves_the_same_listing(seeded):
    from fastapi.testclient import TestClient

    from quollity.surface.api import create_app

    ids, tmp = seeded
    client = TestClient(create_app(evalsets_dir=tmp / "evalsets", data_dir=tmp / "data"))
    body = client.get("/api/datasets").json()
    assert body == D.listing(tmp / "data")
    assert client.post("/api/datasets").status_code == 405  # nothing on this page writes
