"""Jobs (decision 60): an ordinary `quollity` command, run by a backend instead of in this shell.

A job is `quollity <kind> <args>` with resources, so whatever runs it, the run reaches MLflow
exactly as it does from a terminal. Nothing is stored here: a backend keeps its own job state
(podman container labels for `local`; SkyPilot for `cloud`, when it lands) and MLflow keeps the
results. A run a job starts is tagged `quollity.job=<id>` (`quollity.jobs.context`), which is how a job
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

JOB_ENV = "QUOLLITY_JOB_ID"  # set inside a job; quollity.jobs.context turns it into the run tag
JOB_TAG = "quollity.job"
# Who submitted the job. On a team server a cloud job signs in as a service account, which is who
# MLflow records as the run's user (R6), so the person behind it is kept in this tag (proposal §5).
SUBMITTED_BY_ENV = "QUOLLITY_JOB_SUBMITTED_BY"
SUBMITTED_BY_TAG = "quollity.submitted_by"

# Backends by name, imported only when asked for so the base install needs neither.
BACKENDS = {"local": "quollity.jobs.local:LocalBackend", "cloud": "quollity.jobs.cloud:CloudBackend"}


class JobError(ValueError):
    """A job that cannot be submitted, found or acted on, with a reason a person can act on."""


@dataclass(frozen=True)
class Resources:
    """What a job needs from its machine. The local backend takes none of it: it runs on this one."""

    cpus: float | None = None
    memory: str | None = None          # 16g, 512m
    accelerators: str | None = None    # SkyPilot's form: A100:1, H100:8, L4
    infra: str | None = None           # where: runpod, vast, aws, aws/us-east-1, k8s
    use_spot: bool | None = None       # cheaper, and may be taken back; a managed job restarts elsewhere

    def any(self) -> bool:
        return any(v is not None for v in (self.cpus, self.memory, self.accelerators, self.infra, self.use_spot))

    def memory_gb(self) -> float | None:
        if self.memory is None:
            return None
        return float(self.memory[:-1]) * {"k": 1 / 1024**2, "m": 1 / 1024, "g": 1}[self.memory[-1].lower()]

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
        return ["quollity", self.kind, *self.args]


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


def all_jobs() -> list[Job]:
    """Every job on every backend that has any, newest first."""
    from quollity.jobs import local

    found = backend("local").list()
    if (local.spool() / "cloud").is_dir():
        found += backend("cloud").list()
    return sorted(found, key=lambda j: j.created or "", reverse=True)


def locate(job_id: str) -> Backend:
    """The backend that holds *job_id*: each keeps what was asked for in its own folder."""
    from quollity.jobs import local

    if (local.spool() / job_id / "job.json").is_file():
        return backend("local")
    if (local.spool() / "cloud" / job_id / "job.json").is_file():
        return backend("cloud")
    raise JobError(f"no job {job_id!r}")


def backend(name: str = "local") -> Backend:
    if name not in BACKENDS:
        raise JobError(f"backend {name!r}: one of {', '.join(BACKENDS)}")
    module, _, cls = BACKENDS[name].partition(":")
    return getattr(importlib.import_module(module), cls)()
