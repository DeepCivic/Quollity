"""The `cloud` job backend (decision 61): a job as a SkyPilot managed job.

SkyPilot provisions a machine on whichever provider is configured (RunPod, Vast.ai, AWS, GCP,
Kubernetes and others), syncs this checkout to it, installs the project from uv.lock, pulls the
data with DVC, runs `quollity <kind> <args>`, and tears the machine down when the job ends; a managed
job is also restarted on a new machine if a spot instance is taken back. Job state is SkyPilot's.
What was asked for (kind, arguments, submitter) is kept under runs/jobs/cloud/<id>/job.json.

A cloud machine reaches nothing on this one, so a job is refused unless:

- MLFLOW_TRACKING_URI is an http(s) server it can reach, which is where its runs go; and
- DVC's default remote is not a local folder, so `dvc pull` there finds the data.

Credentials go as SkyPilot secrets, never in the task's text: the environment variables the DVC
remote's connection names, and those listed in CLOUD_SECRETS (the MLflow server's, and an OIDC
client for a team server, docs/jobs.md).
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from quollity.jobs import JOB_ENV, SUBMITTED_BY_ENV, Job, JobError, JobSpec, new_id
from quollity.jobs.local import _read, _write, spool
from quollity.provenance import repo_root

SKY_PYTHON_ENV = "QUOLLITY_SKY_PYTHON"  # SkyPilot's interpreter; `make setup-cloud` puts it in .tools
# Passed through as SkyPilot secrets when set here; values never enter job.json or the task text.
CLOUD_SECRETS = ("MLFLOW_TRACKING_TOKEN", "MLFLOW_TRACKING_USERNAME", "MLFLOW_TRACKING_PASSWORD",
                 "QUOLLITY_JOB_CLIENT_ID", "QUOLLITY_JOB_CLIENT_SECRET", "QUOLLITY_OIDC_ISSUER", "HF_TOKEN")
# uv.lock takes torch from the CPU index (decision 8). A GPU job swaps in this CUDA build of the same
# version after `uv sync`; CUDA 13.2 is the older of the two builds PyTorch publishes for 2.15.0.
TORCH_CUDA_INDEX = "https://download.pytorch.org/whl/cu132"
UV_VERSION = "0.13.8"  # newest uv at least two weeks old on 2026-11-30; reads this lock (revision 3)

# SkyPilot's managed-job states -> ours.
_STATES = {
    "PENDING": "queued", "SUBMITTED": "queued", "STARTING": "queued",
    "RUNNING": "running", "RECOVERING": "running", "WINDING_DOWN": "running", "CANCELLING": "running",
    "SUCCEEDED": "succeeded", "CANCELLED": "cancelled",
    "FAILED": "failed", "FAILED_SETUP": "failed", "FAILED_PRECHECKS": "failed",
    "FAILED_NO_RESOURCE": "failed", "FAILED_CONTROLLER": "failed",
}


def sky_python() -> Path:
    if os.environ.get(SKY_PYTHON_ENV):
        return Path(os.environ[SKY_PYTHON_ENV])
    return (repo_root() or Path.cwd()) / ".tools" / "envs" / "skypilot" / "bin" / "python"


def _bridge(req: dict) -> dict:
    py = sky_python()
    if not py.is_file():
        raise JobError("SkyPilot is not installed for this checkout: run `make setup-cloud` (docs/jobs.md)")
    # -I: the bridge's own folder is not put on the import path, so no module of ours can shadow one
    # SkyPilot imports, and no PYTHON* setting of this shell leaks into SkyPilot's interpreter.
    r = subprocess.run([str(py), "-I", str(Path(__file__).with_name("sky_bridge.py"))], input=json.dumps(req),
                       capture_output=True, text=True, cwd=repo_root() or Path.cwd())
    try:
        answer = json.loads(r.stdout)
    except ValueError:
        raise JobError(f"SkyPilot gave no answer (exit {r.returncode}): {r.stderr.strip()[-500:]}") from None
    if "error" in answer:
        raise JobError(f"SkyPilot: {answer['error']}")
    return answer


def _iso(ts: float | None) -> str | None:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="seconds") if ts else None


def _dvc_remote() -> tuple[str, str]:
    """(name, url) of DVC's default remote, read with DVC's own config loader."""
    from dvc.repo import Repo

    cfg = Repo(str(repo_root() or Path.cwd())).config
    name = cfg.get("core", {}).get("remote")
    if not name:
        raise JobError("DVC has no default remote, so a cloud job cannot pull its data")
    return name, str(cfg["remote"][name]["url"])


def _data_secrets(remote: str) -> dict[str, str]:
    """The credentials the remote's connection names, if it came from connections.yaml."""
    from quollity import connections

    conn = connections.load().get(remote)
    missing = conn.missing_env() if conn else []
    if missing:
        raise JobError(f"connection {remote!r} needs {', '.join(missing)} set here to pass to the job")
    return {v: os.environ[v] for v in (conn.env if conn else ())}


def _extras(url: str) -> list[str]:
    scheme = url.split("://", 1)[0] if "://" in url else ""
    return {"s3": ["s3"], "gs": ["gs"], "gcs": ["gs"], "azure": ["azure"]}.get(scheme, [])


def task(spec: JobSpec, job_id: str) -> dict:
    """The SkyPilot task for *spec*: what the bridge launches. Refuses what a cloud machine cannot do."""
    uri = os.environ.get("MLFLOW_TRACKING_URI", "")
    if not uri.startswith(("http://", "https://")):
        raise JobError("a cloud job logs to an MLflow server it can reach: set MLFLOW_TRACKING_URI to its "
                       f"http(s) address (now {uri or 'unset, so the local SQLite file'})")
    remote, url = _dvc_remote()
    if "://" not in url:
        raise JobError(f"DVC's default remote {remote!r} is a folder on this machine ({url}); make a cloud "
                       "connection the default (`quollity connect dvc <name> --default`) and `dvc push`")
    secrets = _data_secrets(remote) | {k: os.environ[k] for k in CLOUD_SECRETS if os.environ.get(k)}
    gpu = bool(spec.resources.accelerators)
    extras = " ".join(f"--extra {e}" for e in ["train", "eval", *_extras(url)])
    setup = [
        "set -e",
        f"python3 -m pip install --user --quiet uv=={UV_VERSION}",
        'export PATH="$HOME/.local/bin:$PATH"',
        f"uv sync --frozen {extras}",
    ]
    if gpu:
        setup.append(f"uv pip install --reinstall-package torch torch==2.15.0 --index-url {TORCH_CUDA_INDEX}")
    setup.append("uv run --no-sync dvc pull")
    run = 'export PATH="$HOME/.local/bin:$PATH"\nuv run --no-sync ' + shlex.join(spec.command())
    res = spec.resources
    resources = {k: v for k, v in {"cpus": res.cpus, "memory": res.memory_gb(),
                                   "accelerators": res.accelerators, "infra": res.infra,
                                   "use_spot": res.use_spot}.items() if v is not None}
    return {"name": job_id, "workdir": str(repo_root() or Path.cwd()), "setup": "\n".join(setup), "run": run,
            "envs": {JOB_ENV: job_id, SUBMITTED_BY_ENV: spec.submitted_by, "MLFLOW_TRACKING_URI": uri},
            "secrets": secrets, "resources": resources}


class CloudBackend:
    name = "cloud"

    def __init__(self, root: Path | None = None):
        self.root = Path(root) if root else spool() / "cloud"

    def _doc(self, job_id: str) -> dict:
        if not (job_id.startswith("j-") and job_id[2:].isalnum()):
            raise JobError(f"no job {job_id!r} on the cloud backend")
        doc = _read(self.root / job_id / "job.json")
        if not doc:
            raise JobError(f"no job {job_id!r} on the cloud backend")
        return doc

    def submit(self, spec: JobSpec) -> Job:
        job_id = new_id()
        t = task(spec, job_id)
        d = self.root / job_id
        d.mkdir(parents=True)
        doc = {"id": job_id, "backend": self.name, "kind": spec.kind, "args": list(spec.args),
               "submitted_by": spec.submitted_by, "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "resources": t["resources"], "secrets": sorted(t["secrets"])}  # names only
        _write(d / "job.json", doc)
        try:
            answer = _bridge({"op": "launch", "task": t})
        except JobError as e:
            _write(d / "job.json", doc | {"launch_error": str(e)})
            raise
        _write(d / "job.json", doc | {"sky_id": answer.get("sky_id")})
        return self._job(doc, self._records().get(job_id))

    def _records(self) -> dict[str, dict]:
        return {r["name"]: r for r in _bridge({"op": "queue"})["jobs"]}

    def _job(self, doc: dict, rec: dict | None) -> Job:
        base = {"id": doc["id"], "backend": self.name, "kind": doc["kind"], "args": tuple(doc["args"]),
                "submitted_by": doc["submitted_by"], "created": doc["created"]}
        if doc.get("launch_error"):
            return Job(**base, state="failed", detail=doc["launch_error"])
        if rec is None:
            return Job(**base, state="queued", detail="not yet in SkyPilot's queue")
        state = _STATES.get(rec["status"] or "", "queued")
        detail = rec.get("failure_reason") or ""
        if rec["status"] == "RECOVERING":
            detail = "the machine was lost (spot instance taken back); restarting on another"
        elif rec.get("infra") and state in ("queued", "running"):
            detail = f"on {rec['infra']}"
        return Job(**base, state=state, started=_iso(rec.get("start_at")), finished=_iso(rec.get("end_at")),
                   detail=detail)

    def get(self, job_id: str) -> Job:
        doc = self._doc(job_id)
        return self._job(doc, None if doc.get("launch_error") else self._records().get(job_id))

    def list(self) -> list[Job]:
        if not self.root.is_dir():
            return []
        docs = [_read(d / "job.json") for d in self.root.iterdir() if (d / "job.json").is_file()]
        records = self._records() if docs else {}
        return sorted((self._job(doc, records.get(doc["id"])) for doc in docs if doc),
                      key=lambda j: j.created or "", reverse=True)

    def logs(self, job_id: str, tail: int | None = None) -> str:
        self._doc(job_id)
        return _bridge({"op": "logs", "name": job_id, "tail": tail})["log"]

    def cancel(self, job_id: str) -> Job:
        job = self.get(job_id)
        if job.state in ("succeeded", "failed", "cancelled"):
            raise JobError(f"job {job_id} has already {job.state}")
        _bridge({"op": "cancel", "name": job_id})
        return job
