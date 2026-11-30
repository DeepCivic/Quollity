"""Where the experimental record lives.

The vendored MLflow refuses the file-based store (./mlruns) unless MLFLOW_ALLOW_FILE_STORE
is set, so the default here is a SQLite database at the repository root. Set
MLFLOW_TRACKING_URI to use a server or another database; this never overrides it.
"""

from __future__ import annotations

import os
from pathlib import Path

import mlflow

from quollity.provenance import repo_root

DEFAULT_DB_NAME = "mlflow.db"


def default_tracking_uri() -> str:
    root = repo_root() or Path.cwd()
    return f"sqlite:///{(root / DEFAULT_DB_NAME).resolve()}"


def configure() -> str:
    """Apply MLFLOW_TRACKING_URI if set, else the repo-root SQLite default. Returns the URI."""
    uri = os.environ.get("MLFLOW_TRACKING_URI") or default_tracking_uri()
    mlflow.set_tracking_uri(uri)
    return uri
