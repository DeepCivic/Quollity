"""mlops.team_auth and mlops.team: token checks, group mapping, user sync, launcher hygiene.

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

from mlops import team, team_auth

ISSUER = "http://kc.test/realms/mlops"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


class _Keys:
    def get_signing_key_from_jwt(self, token):
        return types.SimpleNamespace(key=KEY.public_key())


class FakeStore:
    def __init__(self):
        self.users, self.perms, self.calls = set(), {}, []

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


@pytest.fixture
def store(monkeypatch):
    monkeypatch.setenv(team_auth.ISSUER_ENV, ISSUER)
    monkeypatch.delenv(team_auth.AUDIENCE_ENV, raising=False)
    monkeypatch.setattr(team_auth, "_jwks_client", lambda issuer: _Keys())
    monkeypatch.setattr(team_auth, "_synced", {})
    s = FakeStore()
    # Stand in for MLflow's auth module, which builds a real database at import.
    fake = types.ModuleType("mlflow.server.auth")
    fake.store, fake.auth_config = s, types.SimpleNamespace(admin_username="mlflow-admin")
    monkeypatch.setitem(sys.modules, "mlflow.server.auth", fake)
    return s


def token(key=KEY, alg="RS256", **over):
    now = int(time.time())
    claims = {"iss": ISSUER, "aud": "mlops", "iat": now, "exp": now + 300,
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
    "Bearer " + token(iss="http://evil.test/realms/mlops"),
    "Bearer " + token(key=OTHER_KEY),                          # signed by a key Keycloak does not hold
    "Bearer " + token(exp=None),                               # no expiry at all
    "Bearer " + jwt.encode({"preferred_username": "admin1", "iss": ISSUER, "aud": "mlops",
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
                                      "team-Bad", "default-roles-mlops"]) == {"demo": "MANAGE", "ml": "USE", "x": "USE"}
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
                                  "audience": "mlops", "artifacts_destination": None} | over))


def test_auth_ini_is_private_and_names_our_function(tmp_path):
    ini = team.write_auth_ini(tmp_path / "run", team.database_uri("mlflow_auth", "127.0.0.1", 5433, "p@ss/w"))
    assert stat.S_IMODE(ini.stat().st_mode) == 0o600
    text = ini.read_text()
    assert "authorization_function = mlops.team_auth:authenticate" in text
    assert "default_permission = EDIT" in text
    assert "p%40ss%2Fw@127.0.0.1:5433/mlflow_auth" in text, "password is URL-quoted"


def test_server_env_keeps_secrets_out_of_argv_and_drops_aws(tmp_path):
    environ = {team.PG_PASSWORD_ENV: "s3cret", team.ADMIN_PASSWORD_ENV: "adm", team.SECRET_KEY_ENV: "k",  # pragma: allowlist secret -- made-up test values
               "AWS_PROFILE": "111122223333_FakeRole", "PATH": "/bin"}
    env = team.server_env(_args(), Path(tmp_path / "a.ini"), environ)
    cmd = team.server_command(_args())
    assert "AWS_PROFILE" not in env
    assert env["MLFLOW_BACKEND_STORE_URI"].startswith("postgresql+pg8000://mlflow:s3cret@")  # pragma: allowlist secret -- the made-up test password above
    assert env["MLOPS_OIDC_ISSUER"] == ISSUER
    assert not any("s3cret" in c for c in cmd)
    assert cmd[cmd.index("--host") + 1] == "127.0.0.1"
    assert cmd[cmd.index("--app-name") + 1] == "basic-auth"


def test_missing_secrets_stop_before_anything_starts(monkeypatch, capsys):
    for v in (team.PG_PASSWORD_ENV, team.ADMIN_PASSWORD_ENV, team.SECRET_KEY_ENV):
        monkeypatch.delenv(v, raising=False)
    assert team._run(_args()) == 2
    assert team.PG_PASSWORD_ENV in capsys.readouterr().err
