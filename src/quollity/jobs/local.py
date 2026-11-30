"""The `local` job backend (decision 60): each job is a process on this machine, one at a time.

A job runs `python -m quollity.cli <kind> <args>` with this environment's interpreter, so it sees
exactly what the command sees when typed: the project's .venv, the MCP tool servers eval starts
in podman, the fetched llama.cpp build, the Hugging Face cache. A container would cut it off from
the first three. This is the spool-directory pattern of Slurm and friends:

    runs/jobs/<id>/job.json     what was asked for, by whom, and the supervisor's pid
    runs/jobs/<id>/started.json when it got the slot
    runs/jobs/<id>/log          the command's stdout and stderr
    runs/jobs/<id>/result.json  how it ended, written once by the supervisor

A detached supervisor per job waits for the single run slot (an flock on runs/jobs/.slot), so jobs
queue rather than compete for memory, then runs the command and records the exit. `cancel`
leaves a marker and signals the supervisor, which stops the command and records "cancelled".
The surface and CLI only read these files: nothing else holds job state.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import signal
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from quollity.jobs import JOB_ENV, SUBMITTED_BY_ENV, Job, JobError, JobSpec, new_id
from quollity.provenance import repo_root

DIR_ENV = "QUOLLITY_JOBS_DIR"  # another spool directory (tests, a second checkout)
SLOT = ".slot"


def spool() -> Path:
    if os.environ.get(DIR_ENV):
        return Path(os.environ[DIR_ENV])
    return (repo_root() or Path.cwd()) / "runs" / "jobs"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _write(path: Path, doc: dict) -> None:
    # Write then rename, so a reader never sees half a file.
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, indent=2))
    tmp.replace(path)


def _read(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return None


def _stat(pid: int) -> list[str] | None:
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    except (OSError, IndexError):
        return None


def _start_time(pid: int) -> str | None:
    """The process's start time from /proc, so a reused pid is not mistaken for our supervisor."""
    st = _stat(pid)
    return st[19] if st and len(st) > 19 else None


def _alive(pid: int | None, started: str | None) -> bool:
    if not pid:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass  # exists, owned by someone else: not ours unless the start time says so
    st = _stat(pid)
    if st and st[0] in "ZX":
        return False  # exited, waiting to be reaped: gone as far as the job is concerned
    now = _start_time(pid)
    return now == started if (now and started) else True


def argv(spec: JobSpec) -> list[str]:
    """The process a job runs: this interpreter, so the job has this environment's packages."""
    return [sys.executable, "-m", "quollity.cli", *spec.command()[1:]]


class LocalBackend:
    name = "local"

    def __init__(self, root: Path | None = None):
        self.root = Path(root) if root else spool()

    def _dir(self, job_id: str) -> Path:
        d = self.root / job_id
        # An id is ours (j- and hex); anything else could name a path outside the spool.
        if not (job_id.startswith("j-") and job_id[2:].isalnum()) or not (d / "job.json").is_file():
            raise JobError(f"no job {job_id!r} on the local backend")
        return d

    def submit(self, spec: JobSpec) -> Job:
        if spec.resources.any():
            raise JobError("the local backend runs on this machine as it is; resources apply to the cloud backend")
        job_id = new_id()
        d = self.root / job_id
        d.mkdir(parents=True)
        doc = {"id": job_id, "backend": self.name, "kind": spec.kind, "args": list(spec.args),
               "submitted_by": spec.submitted_by, "created": _now(),
               "argv": argv(spec),
               "cwd": str(repo_root() or Path.cwd())}
        _write(d / "job.json", doc)
        # Started through a launcher that exits at once, so the supervisor is adopted by init and
        # reaped there. Started directly, it would stay a zombie of whoever submitted it (the
        # surface, a long-lived process) and look alive after it ended. The launcher records the pid.
        subprocess.run([sys.executable, "-m", "quollity.jobs.local", "_launch", str(d)], check=True,
                       stdin=subprocess.DEVNULL, cwd=doc["cwd"])
        return self.get(job_id)

    def get(self, job_id: str) -> Job:
        d = self._dir(job_id)
        doc = _read(d / "job.json") or {}
        started = _read(d / "started.json") or {}
        result = _read(d / "result.json")
        base = {"id": doc["id"], "backend": self.name, "kind": doc["kind"], "args": tuple(doc["args"]),
                "submitted_by": doc["submitted_by"], "created": doc["created"], "started": started.get("started")}
        if result:
            return Job(**base, state=result["state"], finished=result["finished"],
                       exit_code=result.get("exit_code"), detail=result.get("detail", ""))
        if _alive(doc.get("pid"), doc.get("pid_started")):
            return Job(**base, state="running" if started else "queued")
        if "pid" not in doc:
            return Job(**base, state="queued")  # submit has not recorded the supervisor yet
        if (d / "cancel").exists():
            # Signalled before it could record anything (it had not set its handler yet).
            return Job(**base, state="cancelled", detail="cancelled before it started")
        return Job(**base, state="failed",
                   detail="stopped without recording how it ended (was the machine restarted?)")

    def list(self) -> list[Job]:
        if not self.root.is_dir():
            return []
        jobs = []
        for d in self.root.iterdir():
            if (d / "job.json").is_file():
                jobs.append(self.get(d.name))
        return sorted(jobs, key=lambda j: j.created or "", reverse=True)

    def logs(self, job_id: str, tail: int | None = None) -> str:
        path = self._dir(job_id) / "log"
        text = path.read_text(errors="replace") if path.is_file() else ""
        if not tail or not text:
            return text
        return "\n".join(text.splitlines()[-tail:]) + "\n"

    def cancel(self, job_id: str) -> Job:
        job = self.get(job_id)
        if job.state in ("succeeded", "failed", "cancelled"):
            raise JobError(f"job {job_id} has already {job.state}")
        d = self._dir(job_id)
        (d / "cancel").touch()
        doc = _read(d / "job.json") or {}
        if _alive(doc.get("pid"), doc.get("pid_started")):
            os.kill(doc["pid"], signal.SIGTERM)
        return job


class _Cancelled(Exception):
    pass


def _supervise(d: Path) -> int:
    """Run one job: wait for the slot, run the command, record how it ended. Never raises."""
    doc = _read(d / "job.json") or {}
    child: list[subprocess.Popen] = []

    def on_term(signum, _frame):
        if child:
            child[0].terminate()  # the command gets SIGTERM; its exit is recorded below
        else:
            raise _Cancelled  # still queued: leave the slot wait

    signal.signal(signal.SIGTERM, on_term)
    finish = lambda state, code=None, detail="": _write(  # noqa: E731
        d / "result.json", {"state": state, "exit_code": code, "finished": _now(), "detail": detail})
    try:
        slot = open(d.parent / SLOT, "a")  # noqa: SIM115 - held for the life of the job
        fcntl.flock(slot, fcntl.LOCK_EX)  # queued until the job before this one finishes
        if (d / "cancel").exists():
            finish("cancelled", detail="cancelled before it started")
            return 0
        _write(d / "started.json", {"started": _now()})
        with open(d / "log", "ab") as log:
            env = dict(os.environ, **{JOB_ENV: doc["id"], SUBMITTED_BY_ENV: doc["submitted_by"]},
                       PYTHONUNBUFFERED="1")
            child.append(subprocess.Popen(doc["argv"], stdin=subprocess.DEVNULL, stdout=log,
                                          stderr=subprocess.STDOUT, cwd=doc["cwd"], env=env))
            code = child[0].wait()
        if code == 0:
            finish("succeeded", 0)  # it finished before a cancel could stop it: that is what happened
        elif (d / "cancel").exists():
            finish("cancelled", code, "cancelled while running")
        else:
            finish("failed", code, f"the command exited with {code}; see the log")
    except _Cancelled:
        finish("cancelled", detail="cancelled before it started")
    except Exception as e:  # noqa: BLE001 - whatever went wrong, the job must say it ended
        finish("failed", detail=f"the job could not run: {type(e).__name__}: {e}")
    return 0


def _launch(d: Path) -> int:
    """Start the job's supervisor in its own session, record its pid, and return at once."""
    doc = _read(d / "job.json") or {}
    proc = subprocess.Popen([sys.executable, "-m", "quollity.jobs.local", "_supervise", str(d)],
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            start_new_session=True, cwd=doc.get("cwd"))
    _write(d / "job.json", doc | {"pid": proc.pid, "pid_started": _start_time(proc.pid)})
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="internal: start or supervise one local job")
    p.add_argument("command", choices=["_launch", "_supervise"])
    p.add_argument("dir")
    a = p.parse_args()
    sys.exit((_launch if a.command == "_launch" else _supervise)(Path(a.dir)))
