"""quollity.team_auth and quollity.team: token checks, group mapping, user sync, launcher hygiene.

Tokens are signed with a key generated here, and the key set is a stand-in, so nothing reaches
Keycloak. The MLflow auth store is a fake that records calls.
"""

import argparse
import stat
import sys
import time
import types
from pathlib import Path

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from flask import Flask

from quollity import team, team_auth

ISSUER = "http://kc.test/realms/quollity"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


class _Keys:
    def get_signing_key_from_jwt(self, token):
        return types.SimpleNamespace(key=KEY.public_key())


class FakeStore:
    def __init__(self):
        self.users, self.perms, self.calls = set(), {}, []
        self.roles, self.grants, self.assigned = {}, {}, {}

    def has_user(self, u):
        return u in self.users

    def create_user(self, u, password):
        self.calls.append(("create", u))
        self.users.add(u)

    def list_user_workspace_permissions(self, u):
        return [types.SimpleNamespace(workspace=w, permission=p) for (uu, w), p in self.perms.items() if uu == u]

    def set_workspace_permission(self, ws, u, perm):
        self.calls.append(("set", ws, u, perm))
        self.perms[(u, ws)] = perm

    def delete_workspace_permission(self, ws, u):
        self.calls.append(("delete", ws, u))
        del self.perms[(u, ws)]

    # Roles: (workspace, name) -> id, id -> grants, and user -> assigned role ids.
    roles: dict
    grants: dict
    assigned: dict

    def get_user(self, u):
        assert u in self.users
        ids = self.__dict__.setdefault("ids", {})
        return types.SimpleNamespace(id=ids.setdefault(u, len(ids) + 1), username=u)

    def get_role_by_name(self, ws, name):
        from mlflow.exceptions import MlflowException

        if (ws, name) not in self.roles:
            raise MlflowException(f"no role {name} in {ws}")
        return types.SimpleNamespace(id=self.roles[(ws, name)])

    def create_role(self, name, ws, description=None):
        self.calls.append(("create_role", ws, name))
        rid = len(self.roles) + 100
        self.roles[(ws, name)] = rid
        self.grants[rid] = []
        return types.SimpleNamespace(id=rid)

    def add_role_permission(self, rid, rtype, pattern, perm):
        self.grants[rid].append((rtype, pattern, perm))

    def list_user_roles(self, uid):
        by_id = {rid: key for key, rid in self.roles.items()}
        return [types.SimpleNamespace(id=rid, workspace=by_id[rid][0], name=by_id[rid][1])
                for rid in self.assigned.get(uid, set())]

    def assign_role_to_user(self, uid, rid):
        self.calls.append(("assign", uid, rid))
        self.assigned.setdefault(uid, set()).add(rid)

    def unassign_role_from_user(self, uid, rid):
        self.calls.append(("unassign", uid, rid))
        self.assigned[uid].discard(rid)

    def members_of(self, ws):
        rid = self.roles.get((ws, team_auth.MEMBERS_ROLE))
        return {u for u in self.users if rid in self.assigned.get(self.get_user(u).id, set())}


@pytest.fixture
def store(monkeypatch):
    monkeypatch.setenv(team_auth.ISSUER_ENV, ISSUER)
    monkeypatch.delenv(team_auth.AUDIENCE_ENV, raising=False)
    monkeypatch.setattr(team_auth, "_jwks_client", lambda issuer: _Keys())
    monkeypatch.setattr(team_auth, "_synced", {})
    # Every team the tests below name; "api" is declared so MLflow's own name check is what refuses it.
    monkeypatch.setenv(team_auth.TEAMS_ENV, "demo,ml,other,x,api")
    s = FakeStore()
    # Stand in for MLflow's auth module, which builds a real database at import.
    fake = types.ModuleType("mlflow.server.auth")
    fake.store, fake.auth_config = s, types.SimpleNamespace(admin_username="mlflow-admin")
    monkeypatch.setitem(sys.modules, "mlflow.server.auth", fake)
    return s


def token(key=KEY, alg="RS256", **over):
    now = int(time.time())
    claims = {"iss": ISSUER, "aud": "quollity", "iat": now, "exp": now + 300,
              "preferred_username": "member1", "groups": ["team-demo"]} | over
    return jwt.encode({k: v for k, v in claims.items() if v is not None}, key, algorithm=alg)


def call(auth_header):
    app = Flask(__name__)
    headers = {"Authorization": auth_header} if auth_header else {}
    with app.test_request_context("/api/2.0/mlflow/users/current", headers=headers):
        return team_auth.authenticate()


def test_valid_token_is_the_user(store):
    a = call("Bearer " + token())
    assert a.username == "member1"
    assert store.perms == {("member1", "demo"): "USE"}


@pytest.mark.parametrize("header", [
    None,
    "Basic bWVtYmVyMTpwdw==",
    "Bearer " + token(exp=int(time.time()) - 120),           # expired beyond the leeway
    "Bearer " + token(aud="someone-else"),
    "Bearer " + token(iss="http://evil.test/realms/quollity"),
    "Bearer " + token(key=OTHER_KEY),                          # signed by a key Keycloak does not hold
    "Bearer " + token(exp=None),                               # no expiry at all
    "Bearer " + jwt.encode({"preferred_username": "admin1", "iss": ISSUER, "aud": "quollity",
                            "iat": 0, "exp": 4102444800}, None, algorithm="none"),
    "Bearer " + token(preferred_username=None),
    "Bearer " + token(preferred_username="mlflow-admin"),     # MLflow's bootstrap admin name
])
def test_refused(store, header):
    r = call(header)
    assert r.status_code == 401
    assert r.headers["WWW-Authenticate"].startswith("Bearer")
    assert not store.calls


def test_no_issuer_configured_fails_closed(store, monkeypatch):
    monkeypatch.delenv(team_auth.ISSUER_ENV)
    assert call("Bearer " + token()).status_code == 401


def test_group_mapping():
    assert team_auth.workspace_roles(["team-demo", "team-demo-admins", "team-ml", "/team-x", "offline_access",
                                      "team-Bad", "default-roles-quollity"]) == {"demo": "MANAGE", "ml": "USE", "x": "USE"}
    # The admin group alone still gives MANAGE, and never a workspace called "demo-admins".
    assert team_auth.workspace_roles(["team-demo-admins"]) == {"demo": "MANAGE"}


def test_sync_creates_once_and_follows_group_changes(store):
    call("Bearer " + token(groups=["team-demo", "team-ml"]))
    assert ("create", "member1") in store.calls
    n = len(store.calls)
    call("Bearer " + token(groups=["team-demo", "team-ml"]))
    assert len(store.calls) == n, "unchanged groups must not write"
    call("Bearer " + token(groups=["team-demo", "team-demo-admins"]))
    assert store.perms == {("member1", "demo"): "MANAGE"}, "left team-ml, became demo admin"
    assert ("delete", "ml", "member1") in store.calls
    assert [c for c in store.calls if c[0] == "create"] == [("create", "member1")]


def test_grant_made_outside_keycloak_is_removed(store):
    store.users.add("member1")
    store.perms[("member1", "other")] = "MANAGE"
    call("Bearer " + token())
    assert store.perms == {("member1", "demo"): "USE"}


# --- launcher ----------------------------------------------------------------------------

def _args(**over):
    return argparse.Namespace(**({"port": 5050, "pg_host": "127.0.0.1", "pg_port": 5433, "issuer": ISSUER,
                                  "audience": "quollity", "artifacts_destination": None,
                                  "username_claims": "preferred_username,email", "groups_claim": "groups", "teams": "demo"} | over))


def test_auth_ini_is_private_and_names_our_function(tmp_path):
    ini = team.write_auth_ini(tmp_path / "run", team.database_uri("mlflow_auth", "127.0.0.1", 5433, "p@ss/w"))
    assert stat.S_IMODE(ini.stat().st_mode) == 0o600
    text = ini.read_text()
    assert "authorization_function = quollity.team_auth:authenticate" in text
    assert "default_permission = EDIT" in text
    assert "p%40ss%2Fw@127.0.0.1:5433/mlflow_auth" in text, "password is URL-quoted"


def test_server_env_keeps_secrets_out_of_argv_and_drops_aws(tmp_path):
    environ = {team.PG_PASSWORD_ENV: "s3cret", team.ADMIN_PASSWORD_ENV: "adm", team.SECRET_KEY_ENV: "k",  # pragma: allowlist secret -- made-up test values
               "AWS_PROFILE": "111122223333_FakeRole", "PATH": "/bin"}
    env = team.server_env(_args(), Path(tmp_path / "a.ini"), environ)
    cmd = team.server_command(_args())
    assert "AWS_PROFILE" not in env
    assert env["MLFLOW_BACKEND_STORE_URI"].startswith("postgresql+pg8000://mlflow:s3cret@")  # pragma: allowlist secret -- the made-up test password above
    assert env["QUOLLITY_OIDC_ISSUER"] == ISSUER
    assert env["QUOLLITY_OIDC_USERNAME_CLAIMS"] == "preferred_username,email" and env["QUOLLITY_OIDC_GROUPS_CLAIM"] == "groups"
    assert not any("s3cret" in c for c in cmd)
    assert cmd[cmd.index("--host") + 1] == "127.0.0.1"
    assert cmd[cmd.index("--app-name") + 1] == "basic-auth"


def test_missing_secrets_stop_before_anything_starts(monkeypatch, capsys):
    for v in (team.PG_PASSWORD_ENV, team.ADMIN_PASSWORD_ENV, team.SECRET_KEY_ENV):
        monkeypatch.delenv(v, raising=False)
    assert team._run(_args()) == 2
    assert team.PG_PASSWORD_ENV in capsys.readouterr().err


class FakeWorkspaces:
    def __init__(self, names=("default",)):
        self.names, self.created = set(names), []

    def list_workspaces(self):
        return [types.SimpleNamespace(name=n) for n in sorted(self.names)]

    def create_workspace(self, ws):
        self.created.append(ws.name)
        self.names.add(ws.name)
        return ws


@pytest.fixture
def workspaces(store, monkeypatch):
    from mlflow.server import workspace_helpers

    monkeypatch.setenv("MLFLOW_ENABLE_WORKSPACES", "true")
    w = FakeWorkspaces()
    monkeypatch.setattr(workspace_helpers, "_get_workspace_store", lambda *a, **k: w)
    return w


def test_team_workspace_is_created_once_from_the_group(store, workspaces):
    call("Bearer " + token(groups=["team-demo"]))
    call("Bearer " + token(preferred_username="admin1", groups=["team-demo", "team-demo-admins"]))
    assert workspaces.created == ["demo"]
    assert store.perms == {("member1", "demo"): "USE", ("admin1", "demo"): "MANAGE"}


def test_group_whose_name_mlflow_refuses_is_skipped(store, workspaces):
    a = call("Bearer " + token(groups=["team-demo", "team-api"]))  # "api" is reserved by MLflow
    assert a.username == "member1"
    assert workspaces.created == ["demo"]
    assert store.perms == {("member1", "demo"): "USE"}


def test_workspaces_off_creates_none(store, monkeypatch):
    monkeypatch.delenv("MLFLOW_ENABLE_WORKSPACES", raising=False)
    call("Bearer " + token())
    assert store.perms == {("member1", "demo"): "USE"}


def test_every_member_edits_every_project_through_one_role_per_team(store):
    call("Bearer " + token(groups=["team-demo"]))
    call("Bearer " + token(preferred_username="admin1", groups=["team-demo", "team-demo-admins"]))
    rid = store.roles[("demo", team_auth.MEMBERS_ROLE)]
    assert store.grants[rid] == [("workspace", "*", "USE"), ("experiment", "*", "EDIT")]
    assert [c for c in store.calls if c[0] == "create_role"] == [("create_role", "demo", "team-members")]
    assert store.members_of("demo") == {"member1", "admin1"}


def test_leaving_the_team_leaves_the_members_role(store):
    call("Bearer " + token(groups=["team-demo", "team-ml"]))
    assert store.members_of("ml") == {"member1"}
    call("Bearer " + token(groups=["team-demo"]))
    assert store.members_of("ml") == set()
    assert store.members_of("demo") == {"member1"}


# --- any OpenID Connect provider (decision 56) -------------------------------------------

def test_a_provider_without_preferred_username_falls_back_to_email(store):
    a = call("Bearer " + token(preferred_username=None, email="ana@example.org", email_verified=True))
    assert a.username == "ana@example.org"


def test_an_unverified_email_is_never_a_username(store):
    r = call("Bearer " + token(preferred_username=None, email="ceo@example.org", email_verified=False))
    assert r.status_code == 401 and not store.calls


def test_username_and_groups_claims_are_configurable(store, monkeypatch):
    monkeypatch.setenv(team_auth.USERNAME_CLAIMS_ENV, "email")
    monkeypatch.setenv(team_auth.GROUPS_CLAIM_ENV, "roles")
    a = call("Bearer " + token(email="ana@example.org", groups=["team-other"], roles="team-demo team-demo-admins"))
    assert a.username == "ana@example.org", "preferred_username ignored when not configured"
    assert store.perms == {("ana@example.org", "demo"): "MANAGE"}, "groups read from `roles`, a space-separated string"


# R6: a run is credited to the person who signed in, whatever the client sent.

def _create_run(body, path="/api/2.0/mlflow/runs/create", method="POST", **over):
    import json as _json

    app = Flask(__name__)
    data = body if isinstance(body, str) else _json.dumps(body)
    with app.test_request_context(path, method=method, data=data, content_type="application/json",
                                  headers={"Authorization": "Bearer " + token(**over)}):
        from flask import request

        a = team_auth.authenticate()
        return a, request.get_json(force=True, silent=True)


def test_create_run_is_credited_to_the_signed_in_user(store):
    a, body = _create_run({"experiment_id": "1", "user_id": "someone-else", "run_name": "r",
                           "tags": [{"key": "mlflow.user", "value": "someone-else"}, {"key": "team", "value": "demo"}]})
    assert a.username == "member1"
    assert body["user_id"] == "member1"
    assert body["tags"] == [{"key": "team", "value": "demo"}, {"key": "mlflow.user", "value": "member1"}]
    assert (body["experiment_id"], body["run_name"]) == ("1", "r")


def test_a_run_created_without_a_user_still_gets_one(store):
    _, body = _create_run({"experiment_id": "1"}, path="/quollity/ajax-api/2.0/mlflow/runs/create")
    assert body["user_id"] == "member1" and body["tags"] == [{"key": "mlflow.user", "value": "member1"}]


def test_a_double_encoded_body_is_credited_too(store):
    import json as _json

    _, body = _create_run(_json.dumps(_json.dumps({"experiment_id": "1", "user_id": "x"})))
    assert body["user_id"] == "member1"


@pytest.mark.parametrize("path,method", [("/api/2.0/mlflow/runs/update", "POST"), ("/api/2.0/mlflow/runs/create", "GET")])
def test_other_requests_are_left_as_sent(store, path, method):
    _, body = _create_run({"experiment_id": "1", "user_id": "someone-else"}, path=path, method=method)
    assert body == {"experiment_id": "1", "user_id": "someone-else"}


def test_a_refused_token_rewrites_nothing(store):
    _, body = _create_run({"user_id": "someone-else"}, aud="someone-else")
    assert body == {"user_id": "someone-else"}


def test_mlflows_own_create_run_handler_records_the_signed_in_user(store, monkeypatch):
    """The rewrite has to reach MLflow's handler, not just our view of the body."""
    import json as _json

    from mlflow.entities import Run, RunData, RunInfo
    from mlflow.server import handlers

    seen = {}

    class Tracking:
        def create_run(self, **kw):
            seen.update(kw)
            info = RunInfo(run_id="r1", experiment_id=kw["experiment_id"], user_id=kw["user_id"], status="RUNNING",
                           start_time=0, end_time=None, lifecycle_stage="active", run_name="r")
            return Run(info, RunData(tags=kw["tags"]))

    monkeypatch.setattr(handlers, "_get_tracking_store", lambda *a, **k: Tracking())
    app = Flask(__name__)
    body = {"experiment_id": "1", "user_id": "someone-else", "tags": [{"key": "mlflow.user", "value": "someone-else"}]}
    with app.test_request_context("/api/2.0/mlflow/runs/create", method="POST", data=_json.dumps(body),
                                  content_type="application/json", headers={"Authorization": "Bearer " + token()}):
        team_auth.authenticate()
        resp = handlers._create_run()
    assert seen["user_id"] == "member1"
    assert {(t.key, t.value) for t in seen["tags"]} == {("mlflow.user", "member1")}
    assert _json.loads(resp.get_data())["run"]["info"]["user_id"] == "member1"


# R11: a group is a team only if the team is declared, so a misspelling creates and grants nothing.

def test_a_misspelt_team_group_creates_no_workspace_and_grants_nothing(store, workspaces, monkeypatch, caplog):
    monkeypatch.setenv(team_auth.TEAMS_ENV, "demo")
    a = call("Bearer " + token(groups=["team-dmeo", "team-dmeo-admins", "team-demo"]))
    assert a.username == "member1"
    assert workspaces.created == ["demo"]
    assert store.perms == {("member1", "demo"): "USE"}
    assert "team-dmeo ignored" in caplog.text and "check the group's spelling" in caplog.text


def test_a_declared_team_still_works_for_members_and_admins(store, workspaces, monkeypatch):
    monkeypatch.setenv(team_auth.TEAMS_ENV, " demo , research ")
    call("Bearer " + token(groups=["team-research"]))
    call("Bearer " + token(preferred_username="admin1", groups=["team-demo", "team-demo-admins"]))
    assert sorted(workspaces.created) == ["demo", "research"]
    assert store.perms == {("member1", "research"): "USE", ("admin1", "demo"): "MANAGE"}


def test_undeclaring_a_team_removes_its_grants_on_the_next_request(store, workspaces, monkeypatch):
    call("Bearer " + token(groups=["team-demo"]))
    assert store.perms == {("member1", "demo"): "USE"}
    monkeypatch.setenv(team_auth.TEAMS_ENV, "research")
    call("Bearer " + token(groups=["team-demo"]))
    assert store.perms == {}


def test_with_no_teams_declared_nobody_gets_one(store, monkeypatch):
    monkeypatch.delenv(team_auth.TEAMS_ENV)
    assert call("Bearer " + token()).username == "member1"
    assert store.perms == {}


@pytest.mark.parametrize("teams,want", [("demo", 0), ("", 2), ("demo,Bad", 2), ("demo-admins", 2), ("team demo", 2)])
def test_the_server_will_not_start_without_valid_declared_teams(monkeypatch, capsys, tmp_path, teams, want):
    for v in (team.PG_PASSWORD_ENV, team.ADMIN_PASSWORD_ENV, team.SECRET_KEY_ENV):
        monkeypatch.setenv(v, "made-up")
    started = []

    class Proc:
        def __init__(self, cmd, env):
            started.append(env)

        def wait(self):
            return 0

    monkeypatch.setattr(team.subprocess, "Popen", Proc)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))  # the auth ini is written here, then removed
    assert team._run(_args(teams=teams)) == want
    if want:
        assert "--teams" in capsys.readouterr().err and not started
    else:
        assert started[0]["QUOLLITY_TEAMS"] == "demo"


# R10: one domain setting reaches the token check too.

@pytest.mark.parametrize("environ,want", [
    ({}, "http://localhost:8180/realms/quollity"),
    ({"QUOLLITY_DOMAIN": "quollity.example.org"}, "https://quollity.example.org:9443/realms/quollity"),
    ({"QUOLLITY_DOMAIN": "quollity.example.org", "QUOLLITY_OIDC_ISSUER": "https://idp.example.org"}, "https://idp.example.org"),
])
def test_the_default_issuer_follows_the_domain(environ, want):
    assert team.default_issuer(environ) == want
