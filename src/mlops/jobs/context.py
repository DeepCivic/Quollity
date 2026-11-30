"""Tag every MLflow run a job starts with the job's id (decision 60).

Registered with MLflow as a run context provider (`mlflow.run_context_provider` in
pyproject.toml), MLflow's own plugin point for tags added at run creation. It is in context only
when MLOPS_JOB_ID is set, which a backend does for the job's process and nothing else does, so
runs started anywhere else are untouched. Imported by MLflow's plugin registry: keep it light.
"""

from __future__ import annotations

import os

from mlflow.tracking.context.abstract_context import RunContextProvider

from mlops.jobs import JOB_ENV, JOB_TAG


class JobContext(RunContextProvider):
    def in_context(self) -> bool:
        return bool(os.environ.get(JOB_ENV))

    def tags(self) -> dict[str, str]:
        return {JOB_TAG: os.environ[JOB_ENV]}
