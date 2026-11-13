"""`mlops surface`: serve the BFF and, when it has been built, the pages."""

from __future__ import annotations

import argparse
import ipaddress
from pathlib import Path

from mlops.provenance import repo_root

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


def serve(*, host: str, port: int, evalsets_dir: str | None, allow_remote: bool) -> int:
    # No authentication, and two endpoints write: a non-loopback bind hands the case sets
    # to the network, so it has to be asked for by name.
    if not _is_loopback(host) and not allow_remote:
        raise SystemExit(f"refusing to bind {host}: the surface has no authentication. Pass --allow-remote to do it anyway.")
    import os

    import uvicorn

    # Each contract read downloads one artefact; MLflow's progress bar per request buries the log.
    os.environ.setdefault("MLFLOW_ENABLE_ARTIFACTS_PROGRESS_BAR", "false")

    from mlops.surface.api import create_app

    dist = static_dir()
    app = create_app(evalsets_dir=Path(evalsets_dir) if evalsets_dir else None, static_dir=dist)
    if not (dist / "index.html").is_file():
        print(f"pages not built ({dist} missing): API only at /api. Build with: cd {UI_DIR} && npm ci && npm run build")
    print(f"mlops surface on http://{host}:{port}")
    uvicorn.run(app, host=host, port=port, log_level="warning")
    return 0


def register(subparsers: argparse._SubParsersAction, name: str) -> None:
    p = subparsers.add_parser(name, help="serve the engineering surface: runs, models, evaluation, quantisation, performance, adjudication")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8600)
    p.add_argument("--evalsets-dir", default=None, help="directory of case sets (default data/evalsets)")
    p.add_argument("--allow-remote", action="store_true", help="permit a non-loopback --host; there is no authentication")
    p.set_defaults(func=lambda a: serve(host=a.host, port=a.port, evalsets_dir=a.evalsets_dir, allow_remote=a.allow_remote))
