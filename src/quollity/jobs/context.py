"""Tag every MLflow run a job starts with the job's id (decision 60).

Registered with MLflow as a run context provider (`mlflow.run_context_provider` in
pyproject.toml), MLflow's own plugin point for tags added at run creation. It is in context only
when QUOLLITY_JOB_ID is set, which a backend does for the job's process and nothing else does, so
runs started anywhere else are untouched.

Only MLflow's plugin registry should import this module. Importing it first, before mlflow, makes
the registry load it half-initialised (it imports mlflow, which loads the plugins) and skip it, so
shared names live in quollity.jobs instead.
"""

from __future__ import annotations

import os

from mlflow.tracking.context.abstract_context import RunContextProvider

from quollity.jobs import JOB_ENV, JOB_TAG, SUBMITTED_BY_ENV, SUBMITTED_BY_TAG


class JobContext(RunContextProvider):
    def in_context(self) -> bool:
        return bool(os.environ.get(JOB_ENV))

    def tags(self) -> dict[str, str]:
        tags = {JOB_TAG: os.environ[JOB_ENV]}
        if os.environ.get(SUBMITTED_BY_ENV):
            tags[SUBMITTED_BY_TAG] = os.environ[SUBMITTED_BY_ENV]
        return tags
