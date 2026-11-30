"""MLflow's `authorization_function` for the team server (decision 54).

oauth2-proxy signs people in and forwards their ID token as `Authorization: Bearer <jwt>`; a
script may send a token the same way. Nothing here is specific to Keycloak (decision 56): any
OpenID Connect provider that signs ID tokens works, by issuer, audience and claim names. To use
several providers at once, or one that is not OpenID Connect (GitHub), put a broker in front
(Keycloak identity brokering, or Dex) so MLflow still trusts one issuer. This module:

1. verifies the token: signature against the realm's published keys, issuer, audience, expiry;
2. makes sure an MLflow user of that name exists, creating it on first sign-in with a random
   password nobody is told, so basic-auth sign-in stays closed for these users;
3. sets the user's workspace roles from the token's groups: `team-<name>` gives USE in
   workspace `<name>` and the team's `team-members` role (edit every project there),
   `team-<name>-admins` gives MANAGE. The identity provider is the one place membership
   is managed, so a direct workspace grant that no group backs is removed. A team's workspace is
   created on the first sign-in of anyone in its group (decided with the owner 2026-11-25:
   teams are made at the provider only); workspaces are never deleted from here. Only teams
   named in QUOLLITY_TEAMS count, so a misspelt group (`team-dmeo`) creates nothing and grants
   nothing (R11);
4. credits a new run to the person who signed in: MLflow takes a run's `user_id` (and the client
   sets the `mlflow.user` tag) from the request, so a script could name anyone (R6). Both are
   rewritten to the signed-in username before MLflow's handler reads the body.

Configured in the auth ini as `authorization_function = quollity.team_auth:authenticate`, with the
issuer and audience in QUOLLITY_OIDC_ISSUER and QUOLLITY_OIDC_AUDIENCE, and the claims that carry the
username and groups in QUOLLITY_OIDC_USERNAME_CLAIMS and QUOLLITY_OIDC_GROUPS_CLAIM. MLflow imports this module
lazily, from inside its auth app, so `mlflow.server.auth` is imported inside functions here.
"""

from __future__ import annotations

import json
import logging
import os
import re
import secrets
import threading
import urllib.request
from functools import lru_cache

import jwt
from flask import Response, request
from werkzeug.datastructures import Authorization

_log = logging.getLogger(__name__)

ISSUER_ENV = "QUOLLITY_OIDC_ISSUER"
AUDIENCE_ENV = "QUOLLITY_OIDC_AUDIENCE"
DEFAULT_AUDIENCE = "quollity"
# Comma-separated, first one present wins. Keycloak sends preferred_username; for a provider that
# sends none, email is the fallback.
USERNAME_CLAIMS_ENV = "QUOLLITY_OIDC_USERNAME_CLAIMS"
DEFAULT_USERNAME_CLAIMS = "preferred_username,email"
GROUPS_CLAIM_ENV = "QUOLLITY_OIDC_GROUPS_CLAIM"
DEFAULT_GROUPS_CLAIM = "groups"
LEEWAY_SECONDS = 30  # clock skew between the provider's host and this one
# Comma-separated team names. A group is only a team if its name is here: the provider is where
# people join teams, and this list is where a team is spelt (R11).
TEAMS_ENV = "QUOLLITY_TEAMS"

# Group name -> (workspace, permission). Admin first: `team-x-admins` would otherwise read as
# membership of a workspace called `x-admins`.
_ADMIN = re.compile(r"^team-(?P<ws>[a-z0-9][a-z0-9-]*)-admins$")
_MEMBER = re.compile(r"^team-(?P<ws>[a-z0-9][a-z0-9-]*)$")
_RANK = {"USE": 1, "MANAGE": 2}

# CreateRun, under /api/2.0 and /ajax-api/2.0, behind any --static-prefix.
_CREATE_RUN_SUFFIX = "/2.0/mlflow/runs/create"
_USER_TAG = "mlflow.user"

# With workspaces on, MLflow gives a resource nobody has a grant on NO permission, not the ini's
# default_permission (packages/mlflow/mlflow/server/auth/__init__.py, `_role_permission_for`;
# only the `default` workspace with grant_default_workspace_access inherits it). "Every member
# edits every project" (decision 51) is therefore a role in each team workspace with a wildcard
# experiment grant, and every member of the team is assigned to it. Deleting a project and
# administering roles still need MANAGE, which only the admin group gets.
MEMBERS_ROLE = "team-members"
MEMBERS_GRANTS = (("workspace", "*", "USE"), ("experiment", "*", "EDIT"))

# username -> the workspace roles last written for them, so a request with unchanged groups
# costs no database write. Per process; a restart re-syncs on each user's next request.
_synced: dict[str, dict[str, str]] = {}
_lock = threading.Lock()


class TokenError(Exception):
    """The request carries no token MLflow should trust."""


def _settings() -> tuple[str, str]:
    issuer = os.environ.get(ISSUER_ENV, "").rstrip("/")
    if not issuer:
        # Misconfiguration, not a bad request: fail closed and say why in the server log.
        raise TokenError(f"{ISSUER_ENV} is not set on the MLflow server")
    return issuer, os.environ.get(AUDIENCE_ENV) or DEFAULT_AUDIENCE


@lru_cache(maxsize=4)
def _jwks_client(issuer: str) -> jwt.PyJWKClient:
    # Discovery, not a provider-specific path, so another OIDC provider needs no code change.
    with urllib.request.urlopen(f"{issuer}/.well-known/openid-configuration", timeout=10) as r:
        jwks_uri = json.load(r)["jwks_uri"]
    # PyJWKClient caches the key set and refetches on an unknown key id (key rotation).
    return jwt.PyJWKClient(jwks_uri, cache_keys=True, timeout=10)


def verify(token: str) -> dict:
    """The token's claims if the issuer signed it for this audience and it has not expired."""
    issuer, audience = _settings()
    try:
        key = _jwks_client(issuer).get_signing_key_from_jwt(token)
        return jwt.decode(token, key.key, algorithms=["RS256", "ES256", "PS256"], audience=audience,
                          issuer=issuer, leeway=LEEWAY_SECONDS,
                          options={"require": ["exp", "iat", "iss", "aud"]})
    except jwt.PyJWTError as e:
        raise TokenError(f"{type(e).__name__}: {e}") from e


def username_from(claims: dict) -> str:
    """The first configured username claim present in *claims*; TokenError if none is usable."""
    names = [c.strip() for c in (os.environ.get(USERNAME_CLAIMS_ENV) or DEFAULT_USERNAME_CLAIMS).split(",") if c.strip()]
    for name in names:
        value = claims.get(name)
        if isinstance(value, str) and value.strip():
            # An address the provider says it has not verified is anyone's to type in.
            if name == "email" and claims.get("email_verified") is False:
                raise TokenError("the token's email is not verified")
            return value.strip()
    raise TokenError(f"token has none of the username claims {names}")


def groups_from(claims: dict) -> list[str]:
    """The configured groups claim as a list of names; a provider may send one space-separated string."""
    raw = claims.get(os.environ.get(GROUPS_CLAIM_ENV) or DEFAULT_GROUPS_CLAIM) or []
    if isinstance(raw, str):
        raw = raw.split()
    return [g for g in raw if isinstance(g, str)] if isinstance(raw, list) else []


def workspace_roles(groups: list[str]) -> dict[str, str]:
    """Group names -> {workspace: USE | MANAGE}, the higher role winning."""
    roles: dict[str, str] = {}
    for g in groups:
        g = g.rsplit("/", 1)[-1]  # a full group path if the mapper is set to send one
        m = _ADMIN.match(g) or _MEMBER.match(g)
        if not m:
            continue
        perm = "MANAGE" if m.re is _ADMIN else "USE"
        ws = m["ws"]
        if _RANK[perm] > _RANK.get(roles.get(ws, ""), 0):
            roles[ws] = perm
    return roles


def declared_teams() -> set[str]:
    return {t.strip() for t in os.environ.get(TEAMS_ENV, "").split(",") if t.strip()}


def only_declared(roles: dict[str, str]) -> dict[str, str]:
    """*roles* without any team that is not declared, each one logged so a typo is visible."""
    teams = declared_teams()
    for ws in sorted(roles.keys() - teams):
        _log.warning("team_auth: group team-%s ignored: %r is not in %s (%s); check the group's spelling",
                     ws, ws, TEAMS_ENV, ", ".join(sorted(teams)) or "no teams declared")
    return {ws: perm for ws, perm in roles.items() if ws in teams}


def _ensure_workspaces(roles: dict[str, str]) -> dict[str, str]:
    """Create each team's workspace if it is missing; drop roles for names MLflow will not take."""
    from mlflow.entities.workspace import Workspace
    from mlflow.environment_variables import MLFLOW_ENABLE_WORKSPACES
    from mlflow.exceptions import MlflowException
    from mlflow.server.workspace_helpers import _get_workspace_store
    from mlflow.store.workspace.abstract_store import WorkspaceNameValidator

    if not MLFLOW_ENABLE_WORKSPACES.get():
        return roles
    kept = {}
    for ws, perm in roles.items():
        try:
            WorkspaceNameValidator.validate(ws)
        except MlflowException as e:
            _log.warning("team_auth: group team-%s ignored: %s", ws, e.message)
            continue
        kept[ws] = perm
    ws_store = _get_workspace_store()
    existing = {w.name for w in ws_store.list_workspaces()}
    for ws in kept.keys() - existing:
        try:
            ws_store.create_workspace(Workspace(name=ws, description=f"Team {ws} (sign-in group team-{ws})"))
            _log.info("team_auth: created workspace %s", ws)
        except MlflowException:
            # Another worker created it first; anything else would surface on the role write below.
            if ws not in {w.name for w in ws_store.list_workspaces()}:
                raise
    return kept


def _sync(store, username: str, roles: dict[str, str]) -> None:
    """Create the MLflow user if new, then make its direct workspace grants equal *roles*."""
    with _lock:
        if _synced.get(username) == roles:
            return
    from mlflow.exceptions import MlflowException

    wanted = roles
    roles = _ensure_workspaces(roles)

    if not store.has_user(username):
        try:
            # The password is never used: this function, not basic auth, signs these users in.
            store.create_user(username, secrets.token_urlsafe(32))
        except MlflowException:
            if not store.has_user(username):  # anything but losing a race with another worker
                raise
    current = {p.workspace: p.permission for p in store.list_user_workspace_permissions(username)}
    for ws, perm in roles.items():
        if current.get(ws) != perm:
            store.set_workspace_permission(ws, username, perm)
    for ws in current.keys() - roles.keys():
        store.delete_workspace_permission(ws, username)

    uid = store.get_user(username).id
    in_members = {r.workspace: r.id for r in store.list_user_roles(uid) if r.name == MEMBERS_ROLE}
    for ws in roles.keys() - in_members.keys():
        store.assign_role_to_user(uid, _members_role(store, ws))
    for ws in in_members.keys() - roles.keys():
        store.unassign_role_from_user(uid, in_members[ws])
    with _lock:
        _synced[username] = dict(wanted)


def _members_role(store, ws: str) -> int:
    """The id of workspace *ws*'s members role, creating it with its grants if missing."""
    from mlflow.exceptions import MlflowException

    try:
        return store.get_role_by_name(ws, MEMBERS_ROLE).id
    except MlflowException:
        pass
    try:
        role = store.create_role(MEMBERS_ROLE, ws, "Every member of the team: edit every project (quollity.team_auth)")
    except MlflowException:
        return store.get_role_by_name(ws, MEMBERS_ROLE).id  # another worker made it first
    for grant in MEMBERS_GRANTS:
        store.add_role_permission(role.id, *grant)
    return role.id


def _unauthorized(reason: str) -> Response:
    _log.info("team_auth: refused: %s", reason)
    res = Response("You are not signed in. Sign in through the team address (oauth2-proxy).", status=401)
    res.headers["WWW-Authenticate"] = 'Bearer realm="mlflow"'
    return res


def authenticate() -> Authorization | Response:
    """MLflow's authorization_function: who is this request from, or a 401."""
    header = request.headers.get("Authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token:
        return _unauthorized("no bearer token")
    try:
        claims = verify(token.strip())
    except TokenError as e:
        return _unauthorized(str(e))
    try:
        username = username_from(claims)
    except TokenError as e:
        return _unauthorized(str(e))

    from mlflow.server.auth import auth_config, store

    # MLflow's own bootstrap admin is a global admin; a provider account of the same name must
    # not inherit that.
    if username == auth_config.admin_username:
        return _unauthorized(f"{username!r} is reserved for MLflow's bootstrap admin")
    _sync(store, username, only_declared(workspace_roles(groups_from(claims))))
    _credit_run(username)
    return Authorization("bearer", {"username": username})


def _credit_run(username: str) -> None:
    """On CreateRun, make the run's user_id and `mlflow.user` tag the signed-in user (R6).

    Runs inside MLflow's before-request hook, ahead of its handler, and replaces the parsed body
    the way MLflow's own request scopers do (`_set_request_field`, packages/mlflow/mlflow/server/
    auth/__init__.py): the handler reads `request.get_json`, which returns the cached body. A body
    that is not a JSON object is left for the handler to refuse.
    """
    if request.method != "POST" or not request.path.endswith(_CREATE_RUN_SUFFIX):
        return
    body = request.get_json(force=True, silent=True)
    if isinstance(body, str):  # older clients double-encode; MLflow decodes it the same way
        try:
            body = json.loads(body)
        except ValueError:
            return
    if not isinstance(body, dict):
        return
    tags = [t for t in body.get("tags") or [] if not (isinstance(t, dict) and t.get("key") == _USER_TAG)]
    body["user_id"] = username
    body["tags"] = [*tags, {"key": _USER_TAG, "value": username}]
    request._cached_json = (body, body)
