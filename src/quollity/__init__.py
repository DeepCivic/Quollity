"""Quollity: a private combined distribution of DVC and MLflow.

Both projects keep their original import names (``import dvc``, ``import mlflow``)
so their CLIs, plugins and entry points keep working. This module just exposes
the bundled versions and the upstream commits they were forked from.
"""

from importlib.metadata import version as _version

__version__ = _version("quollity")

UPSTREAM = {
    "dvc": {"repo": "https://github.com/iterative/dvc", "commit": "b59add99ee667f2b352cc1be337619f965fe3fea"},
    "mlflow": {"repo": "https://github.com/mlflow/mlflow", "commit": "645e9d8844afa7fd5bdc198a1def7f407c624d3b"},
    "mlflow-skills": {"repo": "https://github.com/mlflow/skills", "commit": "630316930230d971e3c555c0be0279506a91c069"},
}


def versions() -> dict[str, str]:
    """Return the installed versions of quollity and its bundled packages."""
    return {name: _version(name) for name in ("quollity", "dvc", "mlflow")}
