"""Forward the signed-in person to the team MLflow server (decision 54).

Behind oauth2-proxy every request to the surface carries the person's ID token as
`Authorization: Bearer`. The surface keeps no session of its own: middleware puts that header
(and the workspace the page chose, `X-MLFLOW-WORKSPACE`) in a context variable for the length
of the request, and `ForwardedIdentity`, registered with MLflow as a request header provider,
adds them to every call the surface makes to MLflow while handling it. MLflow, through
quollity.team_auth, decides what that person may see and do.

Outside a request, or when the surface is not in team mode, the provider is not in context and
adds nothing, so registering it changes nothing for any other MLflow client in this
environment. This module is imported by MLflow's plugin registry, so it imports nothing heavy.
"""

from __future__ import annotations

from contextvars import ContextVar

from mlflow.tracking.request_header.abstract_request_header_provider import RequestHeaderProvider

WORKSPACE_HEADER = "X-MLFLOW-WORKSPACE"
_forwarded: ContextVar[dict[str, str] | None] = ContextVar("quollity_surface_forwarded", default=None)


def headers_from(incoming) -> dict[str, str]:
    """The headers to pass on from an incoming request's headers (a case-insensitive mapping)."""
    out = {}
    if (auth := incoming.get("authorization")) and auth.lower().startswith("bearer "):
        out["Authorization"] = auth
    if ws := (incoming.get(WORKSPACE_HEADER.lower()) or "").strip():
        out[WORKSPACE_HEADER] = ws
    return out


def current() -> dict[str, str]:
    return dict(_forwarded.get() or {})


class ForwardedIdentity(RequestHeaderProvider):
    def in_context(self) -> bool:
        return bool(_forwarded.get())

    def request_headers(self) -> dict[str, str]:
        return current()


def install(app) -> None:
    """Middleware: hold each request's identity for the calls made while serving it."""

    @app.middleware("http")
    async def _forward_identity(request, call_next):
        token = _forwarded.set(headers_from(request.headers))
        try:
            return await call_next(request)
        finally:
            _forwarded.reset(token)
