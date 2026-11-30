"""Sign a job in to the team MLflow server as a service account (decision 61).

A person's ID token lives five minutes; a training job runs for hours. The usual machine-to-machine
answer is the OAuth client credentials grant: the job holds a client id and secret (passed as
SkyPilot secrets, never in the task's text) and asks the provider for a fresh access token whenever
the last one is about to expire. This is an MLflow request header provider (registered in
pyproject.toml), so every call MLflow makes carries `Authorization: Bearer <token>`, which
quollity.team_auth verifies like any other token.

In context only inside a job (QUOLLITY_JOB_ID) that was given QUOLLITY_JOB_CLIENT_ID, QUOLLITY_JOB_CLIENT_SECRET
and QUOLLITY_OIDC_ISSUER, so nothing else is affected. Only MLflow's plugin registry should import it.
"""

from __future__ import annotations

import json
import os
import threading
import time
import urllib.parse
import urllib.request

from mlflow.tracking.request_header.abstract_request_header_provider import RequestHeaderProvider

from quollity.jobs import JOB_ENV

CLIENT_ID_ENV = "QUOLLITY_JOB_CLIENT_ID"
CLIENT_SECRET_ENV = "QUOLLITY_JOB_CLIENT_SECRET"  # pragma: allowlist secret -- the name of a variable, not a value
ISSUER_ENV = "QUOLLITY_OIDC_ISSUER"
EARLY_SECONDS = 60  # fetch a new token this long before the old one expires

_lock = threading.Lock()
_cached: dict[str, float | str] = {}


def _token_endpoint(issuer: str) -> str:
    with urllib.request.urlopen(f"{issuer.rstrip('/')}/.well-known/openid-configuration", timeout=10) as r:
        return json.load(r)["token_endpoint"]


def access_token(now: float | None = None) -> str:
    """A valid access token for the job's client, fetched again shortly before it expires."""
    now = time.time() if now is None else now
    with _lock:
        if _cached.get("token") and now < float(_cached["expires"]) - EARLY_SECONDS:
            return str(_cached["token"])
        body = urllib.parse.urlencode({"grant_type": "client_credentials", "client_id": os.environ[CLIENT_ID_ENV],
                                       "client_secret": os.environ[CLIENT_SECRET_ENV]}).encode()
        req = urllib.request.Request(_token_endpoint(os.environ[ISSUER_ENV]), data=body,
                                     headers={"Content-Type": "application/x-www-form-urlencoded"})
        with urllib.request.urlopen(req, timeout=10) as r:
            answer = json.load(r)
        _cached.update(token=answer["access_token"], expires=now + float(answer.get("expires_in", 300)))
        return answer["access_token"]


class ClientCredentials(RequestHeaderProvider):
    def in_context(self) -> bool:
        return all(os.environ.get(v) for v in (JOB_ENV, CLIENT_ID_ENV, CLIENT_SECRET_ENV, ISSUER_ENV))

    def request_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {access_token()}"}
