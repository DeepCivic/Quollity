"""`quollity surface`: serve the BFF and, when it has been built, the pages."""

from __future__ import annotations

import argparse
import ipaddress
import os
from pathlib import Path

from quollity.provenance import repo_root

UI_DIR = "web"


def static_dir() -> Path:
    return (repo_root() or Path.cwd()) / UI_DIR / "dist"


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


# A credential of the surface's own would be sent instead of each person's (MLflow puts it in
# Authorization after the forwarded header), so every page would act as one account.
_OWN_CREDENTIALS = ("MLFLOW_TRACKING_TOKEN", "MLFLOW_TRACKING_USERNAME", "MLFLOW_TRACKING_PASSWORD")


def serve(*, host: str, port: int, evalsets_dir: str | None, allow_remote: bool, team_server: str | None = None,
          data_dir: str | None = None, notebooks_dir: str | None = None, notebooks_url: str | None = None) -> int:
    # No authentication of its own, and two endpoints write: a non-loopback bind hands the case
    # sets to the network, so it has to be asked for by name. Team mode does not change this:
    # oauth2-proxy is in front, on loopback, and the surface stays behind it.
    if not _is_loopback(host) and not allow_remote:
        raise SystemExit(f"refusing to bind {host}: the surface has no authentication. Pass --allow-remote to do it anyway.")
    from quollity.notebook import hub_url

    try:
        notebooks_url = hub_url(notebooks_url)
    except ValueError as e:
        raise SystemExit(str(e)) from e
    if team_server:
        if set_ := [v for v in _OWN_CREDENTIALS if os.environ.get(v)]:
            raise SystemExit(f"refusing --team-server with {', '.join(set_)} set: each person's own sign-in is forwarded "
                             "to MLflow, and these would replace it. Unset them.")
        os.environ["MLFLOW_TRACKING_URI"] = team_server

    import uvicorn

    # Each contract read downloads one artefact; MLflow's progress bar per request buries the log.
    os.environ.setdefault("MLFLOW_ENABLE_ARTIFACTS_PROGRESS_BAR", "false")

    from quollity.surface.api import create_app

    dist = static_dir()
    app = create_app(evalsets_dir=Path(evalsets_dir) if evalsets_dir else None, static_dir=dist, team=bool(team_server),
                     data_dir=Path(data_dir) if data_dir else None,
                     notebooks_dir=Path(notebooks_dir) if notebooks_dir else None, notebooks_url=notebooks_url)
    if not (dist / "index.html").is_file():
        print(f"pages not built ({dist} missing): API only at /api. Build with: cd {UI_DIR} && npm ci && npm run build")
    print(f"quollity surface on http://{host}:{port}")
    uvicorn.run(app, host=host, port=port, log_level="warning")
    return 0


def register(subparsers: argparse._SubParsersAction, name: str) -> None:
    p = subparsers.add_parser(name, help="serve the engineering surface: runs, models, evaluation, quantisation, performance, adjudication, datasets, notebooks")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8600)
    p.add_argument("--evalsets-dir", default=None, help="directory of case sets (default data/evalsets)")
    p.add_argument("--data-dir", default=None, help="where the datasets' .dvc sidecars live (default data/)")
    p.add_argument("--notebooks-dir", default=None, help="the notebooks folder to list (default notebooks/)")
    p.add_argument("--notebooks-url", default=os.environ.get("QUOLLITY_NOTEBOOKS_URL"), metavar="URL",
                   help="the team's JupyterHub, e.g. http://localhost:4182 (default $QUOLLITY_NOTEBOOKS_URL); "
                        "without it the Notebooks page says how to start one on this machine")
    p.add_argument("--allow-remote", action="store_true", help="permit a non-loopback --host; there is no authentication")
    p.add_argument("--team-server", default=None, metavar="URL",
                   help="the team MLflow server (e.g. http://127.0.0.1:5050); run behind oauth2-proxy, which signs people in, "
                        "and pass each person's token on to MLflow (docs/team.md)")
    p.set_defaults(func=lambda a: serve(host=a.host, port=a.port, evalsets_dir=a.evalsets_dir, allow_remote=a.allow_remote,
                                        team_server=a.team_server, data_dir=a.data_dir,
                                        notebooks_dir=a.notebooks_dir, notebooks_url=a.notebooks_url))
