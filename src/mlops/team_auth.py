"""MLflow's `authorization_function` for the team server (decision 54).

oauth2-proxy signs people in with Keycloak and forwards their ID token as
`Authorization: Bearer <jwt>`; a script may send a Keycloak token the same way. This module:

1. verifies the token: signature against the realm's published keys, issuer, audience, expiry;
2. makes sure an MLflow user of that name exists, creating it on first sign-in with a random
   password nobody is told, so basic-auth sign-in stays closed for these users;
3. sets the user's workspace roles from their Keycloak groups: `team-<name>` gives USE in
   workspace `<name>`, `team-<name>-admins` gives MANAGE. Keycloak is the one place membership
   is managed, so a direct workspace grant that no group backs is removed.

Configured in the auth ini as `authorization_function = mlops.team_auth:authenticate`, with the
issuer and audience in MLOPS_OIDC_ISSUER and MLOPS_OIDC_AUDIENCE. MLflow imports this module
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

ISSUER_ENV = "MLOPS_OIDC_ISSUER"
AUDIENCE_ENV = "MLOPS_OIDC_AUDIENCE"
DEFAULT_AUDIENCE = "mlops"
LEEWAY_SECONDS = 30  # clock skew between Keycloak's host and this one

# Group name -> (workspace, permission). Admin first: `team-x-admins` would otherwise read as
# membership of a workspace called `x-admins`.
_ADMIN = re.compile(r"^team-(?P<ws>[a-z0-9][a-z0-9-]*)-admins$")
_MEMBER = re.compile(r"^team-(?P<ws>[a-z0-9][a-z0-9-]*)$")
_RANK = {"USE": 1, "MANAGE": 2}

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
    # Discovery, not a Keycloak-specific path, so another OIDC provider needs no code change.
    with urllib.request.urlopen(f"{issuer}/.well-known/openid-configuration", timeout=10) as r:
        jwks_uri = json.load(r)["jwks_uri"]
    # PyJWKClient caches the key set and refetches on an unknown key id (Keycloak key rotation).
    return jwt.PyJWKClient(jwks_uri, cache_keys=True, timeout=10)


def verify(token: str) -> dict:
    """The token's claims if Keycloak signed it for this audience and it has not expired."""
    issuer, audience = _settings()
    try:
        key = _jwks_client(issuer).get_signing_key_from_jwt(token)
        return jwt.decode(token, key.key, algorithms=["RS256", "ES256", "PS256"], audience=audience,
                          issuer=issuer, leeway=LEEWAY_SECONDS,
                          options={"require": ["exp", "iat", "iss", "aud"]})
    except jwt.PyJWTError as e:
        raise TokenError(f"{type(e).__name__}: {e}") from e


def workspace_roles(groups: list[str]) -> dict[str, str]:
    """Keycloak group names -> {workspace: USE | MANAGE}, the higher role winning."""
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


def _sync(store, username: str, roles: dict[str, str]) -> None:
    """Create the MLflow user if new, then make its direct workspace grants equal *roles*."""
    with _lock:
        if _synced.get(username) == roles:
            return
    from mlflow.exceptions import MlflowException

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
    with _lock:
        _synced[username] = dict(roles)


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
    username = claims.get("preferred_username")
    if not isinstance(username, str) or not username:
        return _unauthorized("token has no preferred_username")

    from mlflow.server.auth import auth_config, store

    # MLflow's own bootstrap admin is a global admin; a Keycloak account of the same name must
    # not inherit that.
    if username == auth_config.admin_username:
        return _unauthorized(f"{username!r} is reserved for MLflow's bootstrap admin")
    groups = claims.get("groups") or []
    _sync(store, username, workspace_roles([g for g in groups if isinstance(g, str)]))
    return Authorization("bearer", {"username": username})
