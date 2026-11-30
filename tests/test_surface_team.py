"""The surface in team mode (decision 54): the person's token reaches MLflow, the surface keeps none.

The forwarding is checked from inside a request, where MLflow's client would read it; the
Projects endpoints run against a scratch SQLite record. The live sign-in through Keycloak and
oauth2-proxy is in docs/team.md, not here.
"""

import pytest
from fastapi.testclient import TestClient
from mlflow.exceptions import MlflowException
from mlflow.protos.databricks_pb2 import PERMISSION_DENIED

from quollity.surface import forward, queries

TOKEN = "Bearer header.payload.signature"


@pytest.fixture
def record(tmp_path, monkeypatch):
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path / 'mlflow.db'}")
    monkeypatch.chdir(tmp_path)  # experiments' default artefact root lands here, not in the repo
    return tmp_path


def client(record, team: bool) -> TestClient:
    from quollity.surface.api import create_app

    return TestClient(create_app(evalsets_dir=record / "evalsets", team=team))


def test_provider_adds_nothing_outside_a_request():
    p = forward.ForwardedIdentity()
    assert not p.in_context() and p.request_headers() == {}


def test_only_a_bearer_token_and_the_workspace_are_passed_on():
    got = forward.headers_from({"authorization": "Basic dTpw", "x-mlflow-workspace": " demo ", "cookie": "_quollity_surface=x"})
    assert got == {"X-MLFLOW-WORKSPACE": "demo"}
    assert forward.headers_from({"authorization": TOKEN}) == {"Authorization": TOKEN}


def test_team_mode_forwards_each_requests_identity_to_mlflow_calls(record, monkeypatch):
    seen = []
    monkeypatch.setattr(queries, "list_projects", lambda: seen.append(forward.ForwardedIdentity().request_headers()) or [])
    c = client(record, team=True)
    c.get("/api/projects", headers={"Authorization": TOKEN, "X-MLFLOW-WORKSPACE": "demo"})
    c.get("/api/projects", headers={"X-MLFLOW-WORKSPACE": "ml"})
    assert seen == [{"Authorization": TOKEN, "X-MLFLOW-WORKSPACE": "demo"}, {"X-MLFLOW-WORKSPACE": "ml"}], \
        "one request's token must never reach another's calls"
    assert forward.current() == {}


def test_without_team_mode_nothing_is_forwarded(record, monkeypatch):
    seen = []
    monkeypatch.setattr(queries, "list_projects", lambda: seen.append(forward.current()) or [])
    c = client(record, team=False)
    c.get("/api/projects", headers={"Authorization": TOKEN})
    assert seen == [{}]
    assert c.get("/api/team").json() == {"team": False}


def test_projects_list_and_create(record):
    c = client(record, team=False)
    r = c.post("/api/projects", json={"name": " Sanctions screening "})
    assert r.status_code == 201 and r.json()["name"] == "Sanctions screening"
    names = [p["name"] for p in c.get("/api/projects").json()]
    assert "Sanctions screening" in names
    assert c.post("/api/projects", json={"name": "Sanctions screening"}).status_code == 409
    assert c.post("/api/projects", json={"name": ""}).status_code == 422


def test_mlflow_refusal_is_a_403_not_bad_input(record, monkeypatch):
    def deny(name):
        raise MlflowException("Permission denied", error_code=PERMISSION_DENIED)

    monkeypatch.setattr(queries, "create_project", deny)
    r = client(record, team=True).post("/api/projects", json={"name": "x"}, headers={"Authorization": TOKEN})
    assert r.status_code == 403


@pytest.mark.parametrize("var", ["MLFLOW_TRACKING_TOKEN", "MLFLOW_TRACKING_USERNAME"])
def test_team_server_refuses_a_credential_of_its_own(monkeypatch, var):
    from quollity.surface import serve

    monkeypatch.setenv(var, "x")
    with pytest.raises(SystemExit, match=var):
        serve.serve(host="127.0.0.1", port=0, evalsets_dir=None, allow_remote=False, team_server="http://127.0.0.1:5050")


# R9: on the team server, a reviewer is the person signed in, never a typed name.

@pytest.fixture
def writes(record, monkeypatch):
    from quollity.eval import adjudicate, annotate
    from quollity.surface import evalsets

    seen = []
    status = type("St", (), {"as_dict": lambda self: {"ok": True}})()
    monkeypatch.setattr(evalsets, "resolve", lambda root, name: record / name)
    monkeypatch.setattr(adjudicate, "apply_verdicts", lambda path, verdicts, who: seen.append(("verdicts", who)) or status)
    monkeypatch.setattr(adjudicate, "finalise", lambda path, who: seen.append(("finalise", who)) or status)
    monkeypatch.setattr(annotate, "annotate", lambda run, sample, **kw: seen.append(("annotate", kw["reviewer"])) or {"ok": True})
    return seen


WRITES = [
    ("/api/evalsets/s/verdicts", {"verdicts": [{"id": "c1", "verdict": "accept"}]}, "verdicts"),
    ("/api/evalsets/s/finalise", {}, "finalise"),
    ("/api/evaluations/r1/annotations", {"sample_id": "s1", "judgement": "agree"}, "annotate"),
]


@pytest.mark.parametrize("path,body,kind", WRITES)
def test_team_writes_record_the_signed_in_person(record, writes, monkeypatch, path, body, kind):
    monkeypatch.setattr(queries, "team_identity", lambda uri: {"user": "member1", "is_admin": False, "workspaces": ["demo"]})
    c = client(record, team=True)
    assert c.post(path, json=body | {"reviewer": "someone-else"}, headers={"Authorization": TOKEN}).status_code == 200
    assert c.post(path, json=body, headers={"Authorization": TOKEN}).status_code == 200
    assert writes == [(kind, "member1"), (kind, "member1")]


@pytest.mark.parametrize("path,body,kind", WRITES)
def test_a_team_write_mlflow_will_not_sign_in_records_nothing(record, writes, monkeypatch, path, body, kind):
    from mlflow.protos.databricks_pb2 import UNAUTHENTICATED

    def refuse(uri):
        raise MlflowException("not signed in", error_code=UNAUTHENTICATED)

    monkeypatch.setattr(queries, "team_identity", refuse)
    r = client(record, team=True).post(path, json=body | {"reviewer": "someone-else"})
    assert r.status_code == 401 and writes == []


@pytest.mark.parametrize("path,body,kind", WRITES)
def test_off_the_team_server_the_typed_name_is_recorded_and_required(record, writes, path, body, kind):
    c = client(record, team=False)
    assert c.post(path, json=body | {"reviewer": " ana "}).status_code == 200
    assert c.post(path, json=body).status_code == 422
    assert c.post(path, json=body | {"reviewer": "  "}).status_code == 422
    assert writes == [(kind, "ana")]
