"""Jobs (decision 60): an ordinary `mlops` command, run by a backend instead of in this shell.

A job is `mlops <kind> <args>` with resources, so whatever runs it, the run reaches MLflow
exactly as it does from a terminal. Nothing is stored here: a backend keeps its own job state
(podman container labels for `local`; SkyPilot for `cloud`, when it lands) and MLflow keeps the
results. A run a job starts is tagged `mlops.job=<id>` (`mlops.jobs.context`), which is how a job
links to its runs.

States follow the usual job lifecycle (Kubernetes Jobs, Slurm, SkyPilot): queued, running, then
one of succeeded, failed or cancelled.
"""

from __future__ import annotations

import getpass
import importlib
import secrets
from dataclasses import asdict, dataclass, field
from typing import Protocol

# The commands that do work worth queueing; anything else is quick enough to run directly.
KINDS = ("train", "eval", "quantise", "perf")
STATES = ("queued", "running", "succeeded", "failed", "cancelled")
FINISHED = frozenset({"succeeded", "failed", "cancelled"})

JOB_ENV = "MLOPS_JOB_ID"  # set inside a job; mlops.jobs.context turns it into the run tag
JOB_TAG = "mlops.job"

# Backends by name, imported only when asked for so the base install needs neither.
BACKENDS = {"local": "mlops.jobs.local:LocalBackend"}


class JobError(ValueError):
    """A job that cannot be submitted, found or acted on, with a reason a person can act on."""


@dataclass(frozen=True)
class Resources:
    cpus: float | None = None
    memory: str | None = None  # podman's form: 16g, 512m

    def __post_init__(self):
        if self.cpus is not None and not self.cpus > 0:
            raise JobError("cpus must be more than 0")
        if self.memory is not None and not (self.memory[:-1].isdigit() and self.memory[-1].lower() in "kmg"):
            raise JobError(f"memory {self.memory!r}: a number then k, m or g, e.g. 16g")


@dataclass(frozen=True)
class JobSpec:
    kind: str
    args: tuple[str, ...] = ()
    resources: Resources = field(default_factory=Resources)
    submitted_by: str = field(default_factory=getpass.getuser)

    def __post_init__(self):
        if self.kind not in KINDS:
            raise JobError(f"kind {self.kind!r}: a job runs one of {', '.join(KINDS)}")
        if not all(isinstance(a, str) for a in self.args):
            raise JobError("args are strings, passed to the command as they are")
        if not self.submitted_by:
            raise JobError("a job needs the name of whoever submitted it")

    def command(self) -> list[str]:
        """What the job runs. A list, never a shell string, so an argument cannot become a command."""
        return ["mlops", self.kind, *self.args]


@dataclass(frozen=True)
class Job:
    id: str
    backend: str
    kind: str
    args: tuple[str, ...]
    state: str
    submitted_by: str
    created: str | None = None   # ISO 8601, as the backend reports it
    started: str | None = None
    finished: str | None = None
    exit_code: int | None = None
    detail: str = ""             # why it failed, in words, when the backend says

    def as_dict(self) -> dict:
        d = asdict(self)
        d["args"] = list(self.args)
        return d


class Backend(Protocol):
    name: str

    def submit(self, spec: JobSpec) -> Job: ...
    def list(self) -> list[Job]: ...
    def get(self, job_id: str) -> Job: ...
    def logs(self, job_id: str, tail: int | None = None) -> str: ...
    def cancel(self, job_id: str) -> Job: ...


def new_id() -> str:
    return "j-" + secrets.token_hex(6)


def backend(name: str = "local") -> Backend:
    if name not in BACKENDS:
        raise JobError(f"backend {name!r}: one of {', '.join(BACKENDS)}")
    module, _, cls = BACKENDS[name].partition(":")
    return getattr(importlib.import_module(module), cls)()
