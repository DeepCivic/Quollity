"""Connections (decision 52), exercised against fsspec's in-memory store: no network, no cloud."""

import subprocess
import sys
from pathlib import Path

import fsspec
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from quollity import cli, connections as C
from quollity.ingest.identity import identify
from quollity.ingest.reader import open_input

FIX = Path(__file__).parent / "fixtures" / "ingest"


@pytest.fixture
def conns(tmp_path, monkeypatch):
    f = tmp_path / "connections.yaml"
    f.write_text("# kept\nlocal:\n  url: store\n")
    monkeypatch.setenv(C.ENV_FILE, str(f))
    return f


@pytest.fixture
def memstore(monkeypatch):
    # memory:// stands in for a cloud store here only; the shipped allowlist refuses it.
    monkeypatch.setitem(C.KINDS, "memory", "memory")
    monkeypatch.setitem(C.OPTIONS, "memory", {})
    fs = fsspec.filesystem("memory")
    for state, ids in (("NSW", [1, 2]), ("ACT", [3])):
        fs.makedirs(f"/bkt/people/state={state}", exist_ok=True)
        with fs.open(f"/bkt/people/state={state}/part-0.parquet", "wb") as fh:
            pq.write_table(pa.table({"id": ids}), fh)
    yield fs
    fs.rm("/bkt", recursive=True)


def test_add_appends_and_keeps_comments(conns):
    C.add("team", "s3://b/p", {"endpoint_url": "http://seaweed:8333"}, ["AWS_ACCESS_KEY_ID"], conns)
    text = conns.read_text()
    assert text.startswith("# kept\n") and "team:" in text
    team = C.load(conns)["team"]
    assert (team.kind, team.options, team.env) == ("s3", {"endpoint_url": "http://seaweed:8333"}, ("AWS_ACCESS_KEY_ID",))
    with pytest.raises(C.ConnectionsError, match="already exists"):
        C.add("team", "s3://b/q", {}, [], conns)


@pytest.mark.parametrize("url,options,env,match", [
    ("s3://b", {"secret_access_key": "x"}, [], "not allowed"),          # a secret is never an option
    ("s3://user:pw@b", {}, [], "user or password"),  # pragma: allowlist secret - fixture proving such a URL is refused
    ("az://c/p?sv=1&sig=abc", {}, [], "query string"),                 # Azure SAS token in the url
    ("s3://b", {"endpoint_url": "http://u:p@host"}, [], "carries a user"),  # pragma: allowlist secret - refused fixture
    ("ftp://host/x", {}, [], "not supported"),
    ("s3://b", {}, ["lower-case"], "environment variable names"),
])
def test_secrets_and_unknowns_are_refused(conns, url, options, env, match):
    with pytest.raises(C.ConnectionsError, match=match):
        C.add("bad", url, options, env, conns)
    assert "bad:" not in conns.read_text()


def _dvc_repo(path):
    subprocess.run(["git", "init", "-q"], cwd=path, check=True)
    subprocess.run([sys.executable, "-m", "dvc", "init", "-q"], cwd=path, check=True)


def test_local_path_is_relative_to_the_file_and_committed_relative_to_dot_dvc(conns, tmp_path):
    local = C.get("local")
    assert local.location() == str(tmp_path / "store")
    _dvc_repo(tmp_path)
    C.write_dvc_remote(local, default=False, repo=tmp_path)
    # Once relative, not twice: ../store from .dvc/ is <repo>/store.
    assert "url = ../store" in (tmp_path / ".dvc" / "config").read_text()


def test_spec_only_matches_declared_names(conns):
    assert C.split_spec("local:a/b")[1] == "a/b"
    for spec in ("nope:a", "/abs/path", "s3://b/k", "plain"):
        assert C.split_spec(spec) is None


def test_test_reports_unset_credentials_without_connecting(conns, monkeypatch):
    monkeypatch.delenv("QUOLLITY_TEST_UNSET", raising=False)
    C.add("cloud", "s3://b", {}, ["QUOLLITY_TEST_UNSET"], conns)
    r = C.test(C.get("cloud"))
    assert not r["reachable"] and "QUOLLITY_TEST_UNSET" in r["detail"]
    assert C.get("cloud").public()["env"] == [{"name": "QUOLLITY_TEST_UNSET", "set": False}]


def test_test_answers_for_a_reachable_store(conns, tmp_path):
    (tmp_path / "store").mkdir()
    assert C.test(C.get("local"))["reachable"]


def test_mlflow_destination_translates_per_backend(tmp_path):
    s3 = C._validate("s", {"url": "s3://b/p", "options": {"endpoint_url": "http://e"}}, tmp_path)
    assert C.mlflow_destination(s3, "art") == ("s3://b/p/art", {"MLFLOW_S3_ENDPOINT_URL": "http://e"})
    az = C._validate("a", {"url": "az://cont/p", "options": {"account_name": "acct"}}, tmp_path)
    assert C.mlflow_destination(az)[0] == "wasbs://cont@acct.blob.core.windows.net/p"
    with pytest.raises(C.ConnectionsError, match="account_name"):
        C.mlflow_destination(C._validate("a", {"url": "az://cont"}, tmp_path))


def test_dvc_remote_is_written_with_mapped_options(tmp_path):
    _dvc_repo(tmp_path)
    conn = C._validate("team", {"url": "s3://b/p", "options": {"endpoint_url": "http://e", "profile": "t"}}, tmp_path)
    C.write_dvc_remote(conn, default=True, repo=tmp_path)
    cfg = (tmp_path / ".dvc" / "config").read_text()
    assert "remote = team" in cfg and "url = s3://b/p" in cfg and "endpointurl = http://e" in cfg and "profile = t" in cfg


def test_ingest_reads_a_remote_connection_and_hashes_what_it_read(conns, memstore, tmp_path):
    C.add("mem", "memory://bkt", {}, [], conns)
    inp = open_input("mem:people")
    assert inp.url == "memory://bkt/people" and len(inp.files) == 2 and inp.count_rows() == 3
    assert sorted(inp.dataset.to_table().column("state").to_pylist()) == ["ACT", "NSW", "NSW"]
    ident = identify(inp)
    assert (ident.kind, ident.path, ident.nfiles) == ("content-hash", "memory://bkt/people", 2)

    # The same bytes on local disk give the same content hash: the formula does not depend on where they live.
    for f in inp.files:
        dest = tmp_path / "copy" / f.relative_to(inp.base)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(memstore.cat_file(str(f)))
    assert identify(open_input(tmp_path / "copy")).hash == ident.hash

    assert len(open_input("mem:people/*/*.parquet").files) == 2


def test_a_remote_manifest_is_preferred_over_hashing(conns, memstore):
    memstore.pipe_file("/bkt/people/manifest.json", b'{"run": 1}')
    C.add("mem", "memory://bkt", {}, [], conns)
    ident = identify(open_input("mem:people"))
    assert ident.kind == "manifest" and ident.source.endswith("manifest.json")


def test_cli_list_url_and_failing_test_exit_codes(conns, capsys, monkeypatch):
    monkeypatch.delenv("QUOLLITY_TEST_UNSET", raising=False)
    assert cli.main(["connect", "url", "local:x"]) == 0
    assert capsys.readouterr().out.strip().endswith("store/x")
    assert cli.main(["connect", "add", "cloud", "s3://b", "--env", "QUOLLITY_TEST_UNSET"]) == 0
    assert cli.main(["connect", "test", "cloud"]) == 1
    assert cli.main(["connect", "url", "unknown:x"]) == 2
    capsys.readouterr()
    assert cli.main(["connect", "mlflow", "cloud:art"]) == 0
    assert capsys.readouterr().out.strip() == "mlflow server --artifacts-destination s3://b/art"


def test_surface_lists_and_tests_without_leaking_values(conns, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from quollity.surface.api import create_app

    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path / 'mlflow.db'}")
    monkeypatch.setenv("QUOLLITY_TEST_SECRET", "hunter2")
    C.add("cloud", "s3://b", {}, ["QUOLLITY_TEST_SECRET"], conns)
    client = TestClient(create_app(evalsets_dir=tmp_path))
    body = client.get("/api/connections")
    assert body.status_code == 200 and "hunter2" not in body.text
    assert [c["name"] for c in body.json()] == ["local", "cloud"]
    assert client.get("/api/connections/local/test").json()["name"] == "local"
    assert client.get("/api/connections/nope/test").status_code == 404


def test_a_local_connection_to_one_dvc_file_keeps_its_dvc_identity(conns, tmp_path, monkeypatch):
    _dvc_repo(tmp_path)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "d").mkdir()
    pq.write_table(pa.table({"a": [1, 2]}), tmp_path / "d" / "x.parquet")
    subprocess.run([sys.executable, "-m", "dvc", "add", "-q", "d/x.parquet"], cwd=tmp_path, check=True)
    C.add("here", ".", {}, [], conns)
    by_path, by_conn = identify(open_input("d/x.parquet")), identify(open_input("here:d/x.parquet"))
    assert by_conn.kind == "dvc" and (by_conn.hash, by_conn.source) == (by_path.hash, by_path.source)


@pytest.mark.parametrize("text", ["{local: {url: store}}\n", "local:\n  url: store\n...\n"])
def test_add_refuses_a_layout_it_cannot_append_to_and_leaves_the_file_alone(conns, text):
    conns.write_text(text)
    with pytest.raises(C.ConnectionsError, match="cannot append"):
        C.add("team", "s3://b", {}, [], conns)
    assert conns.read_text() == text


def test_dvc_remote_keeps_keys_set_by_hand(tmp_path):
    _dvc_repo(tmp_path)
    conn = C._validate("team", {"url": "s3://b/p"}, tmp_path)
    C.write_dvc_remote(conn, default=False, repo=tmp_path)
    subprocess.run([sys.executable, "-m", "dvc", "remote", "modify", "team", "allow_anonymous_login", "true"], cwd=tmp_path, check=True)
    C.write_dvc_remote(conn, default=False, repo=tmp_path)
    assert "allow_anonymous_login = true" in (tmp_path / ".dvc" / "config").read_text()


@pytest.mark.parametrize("text,status", [("local: [unclosed\n", 400), ("local:\n  url: ftp://x\n", 400)])
def test_surface_answers_400_for_a_broken_file_and_404_only_for_an_unknown_name(conns, tmp_path, monkeypatch, text, status):
    from fastapi.testclient import TestClient

    from quollity.surface.api import create_app

    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path / 'mlflow.db'}")
    client = TestClient(create_app(evalsets_dir=tmp_path))
    conns.write_text(text)
    assert client.get("/api/connections").status_code == status
    assert client.get("/api/connections/local/test").status_code == status
    conns.write_text("local:\n  url: store\n")
    assert client.get("/api/connections/nope/test").status_code == 404


def test_a_missing_bucket_is_not_reachable_but_an_empty_prefix_is(conns, memstore):
    C.add("typo", "memory://no-such-bucket/p", {}, [], conns)
    C.add("fresh", "memory://bkt/not-yet-written", {}, [], conns)
    missing, empty = C.test(C.get("typo")), C.test(C.get("fresh"))
    assert not missing["reachable"] and "no-such-bucket" in missing["detail"]
    assert empty["reachable"] and "nothing at" in empty["detail"]


# R2: a sub-path names something inside its connection, never outside it.

@pytest.mark.parametrize("sub", ["../../x", "a/../../x", "/../x"])
def test_a_local_sub_path_cannot_climb_out(conns, sub):
    with pytest.raises(C.ConnectionsError, match="outside the connection"):
        C.get("local", conns).location(sub)


def test_an_absolute_local_sub_path_stays_under_the_root(conns):
    root = conns.parent / "store"
    assert C.get("local", conns).location("/etc/passwd") == str(root / "etc" / "passwd")


@pytest.mark.parametrize("sub,want", [("", "store"), ("a/b", "store/a/b"), ("a/../b", "store/b"), ("./a/", "store/a")])
def test_a_local_sub_path_inside_the_root_still_resolves(conns, sub, want):
    assert C.get("local", conns).location(sub) == str(conns.parent / want)


def test_a_remote_sub_path_with_dotdot_is_refused(conns):
    C.add("team", "s3://b/prefix", {}, [], conns)
    team = C.get("team", conns)
    assert team.location("/x/y") == "s3://b/prefix/x/y"
    with pytest.raises(C.ConnectionsError, match="climbs out"):
        team.location("../other-team/x")


def test_url_command_refuses_an_escape_with_exit_2(conns, capsys):
    assert cli.main(["connect", "url", "local:../../etc/passwd"]) == 2
    assert "outside the connection" in capsys.readouterr().err


def test_ingest_refuses_an_escape_without_a_traceback(conns, capsys):
    assert cli.main(["ingest", "inspect", "local:../../etc"]) == 2
    assert "outside the connection" in capsys.readouterr().err


# R4: identifying values stay out of connections.yaml and out of Test's detail. Every value here
# is made up, and the key ID is assembled so no scanner sees a credential-shaped literal.
FAKE_KEY_ID = "AKIA" + "Q" * 16
FAKE_ACCOUNT = "1111" + "2222" + "3333"


@pytest.mark.parametrize("env", [FAKE_KEY_ID, "ASIA" + "7" * 16, f"ROLE_{FAKE_ACCOUNT}"])
def test_an_env_entry_that_looks_like_a_key_or_account_is_refused(conns, env):
    with pytest.raises(C.ConnectionsError, match="looks like an access key or account ID"):
        C.add("team", "s3://b", {}, [env], conns)


@pytest.mark.parametrize("env", ["AWS_ACCESS_KEY_ID", "AKIA_FOR_DEMO", "TOKEN_12345678901", "ROLE_1234567890123"])
def test_ordinary_env_names_are_still_accepted(conns, env):
    assert C.add("team", "s3://b", {}, [env], conns).env == (env,)


def test_test_detail_hides_profile_names_and_account_ids(conns, monkeypatch):
    profile = f"{FAKE_ACCOUNT}_FakeRole"
    monkeypatch.setenv("AWS_PROFILE", profile)
    C.add("team", "s3://b", {"profile": "other-profile"}, [], conns)
    conn = C.get("team", conns)

    def boom(self, sub="", **extra):
        raise RuntimeError(f"The config profile ({profile}) could not be found; also other-profile; account {FAKE_ACCOUNT}")

    monkeypatch.setattr(C.Connection, "filesystem", boom)
    detail = C.test(conn)["detail"]
    assert FAKE_ACCOUNT not in detail and "FakeRole" not in detail and "other-profile" not in detail
    assert detail == "RuntimeError: The config profile (<profile>) could not be found; also <profile>; account <account>"


# R3: Test gives up after its own limit instead of waiting out a connect timeout.

def test_test_gives_up_on_a_store_that_never_answers(conns, monkeypatch):
    import threading
    import time

    release = threading.Event()

    def hangs(self, sub="", **extra):
        release.wait(30)  # stands in for botocore against an unroutable endpoint
        raise AssertionError("not reached within the test")

    monkeypatch.setattr(C, "TEST_TIMEOUT_S", 0.2)
    monkeypatch.setattr(C.Connection, "filesystem", hangs)
    started = time.monotonic()
    try:
        assert C.test(C.get("local", conns)) == {"reachable": False, "detail": "no answer within 0.2 s"}
        assert time.monotonic() - started < 5
    finally:
        release.set()


def test_test_still_answers_a_store_that_does(conns):
    (conns.parent / "store").mkdir()
    assert C.test(C.get("local", conns))["reachable"] is True


def test_an_s3_probe_is_told_to_fail_fast(conns, monkeypatch):
    seen = {}

    def record(self, sub="", **extra):
        seen.update(extra)
        raise RuntimeError("stop here")

    monkeypatch.setattr(C.Connection, "filesystem", record)
    C.add("team", "s3://b", {}, [], conns)
    C.test(C.get("team", conns))
    assert seen["config_kwargs"]["connect_timeout"] <= C.TEST_TIMEOUT_S
    assert seen["config_kwargs"]["retries"] == {"max_attempts": 1}
