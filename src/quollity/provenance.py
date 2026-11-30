"""Execution conditions for a run: what code, data tooling, packages and hardware were used.

Decision 5: every experiment captures its execution conditions, and energy is recorded as
*not measured* when no instrument is readable rather than silently omitted. Everything here
is plain stdlib plus MLflow so it works in the base install; torch is imported only if present.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import resource
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

import mlflow

import quollity

# Packages whose versions matter to reproducibility. Missing ones are recorded as absent.
_TRACKED_PACKAGES = (
    "quollity", "dvc", "mlflow", "torch", "transformers", "trl", "peft", "datasets",
    "accelerate", "safetensors", "inspect-ai", "inspect-mlflow", "mcp",
)

TAG_PREFIX = "quollity.env."


def repo_root(start: Path | None = None) -> Path | None:
    """Nearest ancestor containing a .git directory, or None."""
    p = (start or Path.cwd()).resolve()
    for candidate in (p, *p.parents):
        if (candidate / ".git").exists():
            return candidate
    return None


def _git(root: Path, *args: str) -> str | None:
    try:
        out = subprocess.run(
            ["git", "-C", str(root), *args], capture_output=True, text=True, check=True, timeout=30
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip()


def code_revision(root: Path | None) -> dict[str, Any]:
    """Commit, branch and dirtiness via the git CLI.

    MLflow's own GitInfo (mlflow.genai.git_versioning) needs GitPython and refuses a
    detached HEAD; this stays usable in CI checkouts and keeps the dependency set unchanged.
    """
    if root is None:
        return {"commit": None, "branch": None, "dirty": None}
    status = _git(root, "status", "--porcelain", "--untracked-files=no")
    return {
        "commit": _git(root, "rev-parse", "HEAD"),
        "branch": _git(root, "rev-parse", "--abbrev-ref", "HEAD"),
        "dirty": None if status is None else bool(status),
    }


def file_sha256(path: Path) -> str | None:
    if not path.is_file():
        return None
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def package_versions() -> dict[str, str | None]:
    out: dict[str, str | None] = {}
    for name in _TRACKED_PACKAGES:
        try:
            out[name] = version(name)
        except PackageNotFoundError:
            out[name] = None
    return out


def _cpu_model() -> str | None:
    try:
        with open("/proc/cpuinfo") as f:
            for line in f:
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or None


def _gpus() -> list[str]:
    try:
        import torch
    except ImportError:
        return []
    if not torch.cuda.is_available():
        return []
    return [torch.cuda.get_device_name(i) for i in range(torch.cuda.device_count())]


def hardware() -> dict[str, Any]:
    mem = None
    try:
        mem = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (ValueError, OSError, AttributeError):
        pass
    return {
        "os": platform.platform(),
        "machine": platform.machine(),
        "cpu_model": _cpu_model(),
        "cpu_count": os.cpu_count(),
        "memory_bytes": mem,
        "gpus": _gpus(),
    }


@dataclass
class ExecutionConditions:
    code: dict[str, Any]
    upstream: dict[str, dict[str, str]]
    lockfile_sha256: str | None
    python: str
    packages: dict[str, str | None]
    hardware: dict[str, Any]
    captured_at: float = field(default_factory=time.time)

    def to_tags(self) -> dict[str, str]:
        """Flat, searchable tags. Nested detail goes in the JSON artefact, not here."""
        tags = {
            f"{TAG_PREFIX}code.commit": str(self.code.get("commit")),
            f"{TAG_PREFIX}code.dirty": str(self.code.get("dirty")).lower(),
            f"{TAG_PREFIX}lockfile.sha256": str(self.lockfile_sha256),
            f"{TAG_PREFIX}python": self.python,
            f"{TAG_PREFIX}cpu": str(self.hardware.get("cpu_model")),
            f"{TAG_PREFIX}gpus": ",".join(self.hardware.get("gpus") or []) or "none",
        }
        for name, sha in ((k, v["commit"]) for k, v in self.upstream.items()):
            tags[f"{TAG_PREFIX}upstream.{name}"] = sha
        for name, ver in self.packages.items():
            if ver is not None:
                tags[f"{TAG_PREFIX}pkg.{name}"] = ver
        return tags


def capture(root: Path | None = None) -> ExecutionConditions:
    root = root or repo_root()
    return ExecutionConditions(
        code=code_revision(root),
        upstream=quollity.UPSTREAM,
        lockfile_sha256=file_sha256(root / "uv.lock") if root else None,
        python=sys.version.split()[0],
        packages=package_versions(),
        hardware=hardware(),
    )


def log_execution_conditions(conditions: ExecutionConditions | None = None) -> ExecutionConditions:
    """Attach the conditions to the active MLflow run as tags plus a JSON artefact."""
    conditions = conditions or capture()
    mlflow.set_tags(conditions.to_tags())
    mlflow.log_dict(asdict(conditions), "provenance/execution_conditions.json")
    return conditions


# --- resource and energy measurement ------------------------------------------------------

_RAPL_ROOT = Path("/sys/class/powercap")


def _rapl_domains() -> list[Path]:
    """Top-level RAPL package domains (intel-rapl:N, not their subzones)."""
    if not _RAPL_ROOT.is_dir():
        return []
    domains = []
    for d in sorted(_RAPL_ROOT.glob("intel-rapl:*")):
        if d.name.count(":") == 1 and (d / "energy_uj").is_file():
            domains.append(d)
    return domains


def _read_uj(domain: Path) -> int | None:
    try:
        return int((domain / "energy_uj").read_text().strip())
    except (OSError, ValueError):
        # Unreadable is the common case: the counter is root-only on most distributions.
        return None


class ResourceMeter:
    """Wall-clock, CPU time, peak RSS and (when readable) RAPL energy for a block of work.

    Usage::

        with ResourceMeter() as meter:
            train()
        mlflow.log_metrics(meter.metrics())
        mlflow.set_tags(meter.tags())
    """

    def __init__(self) -> None:
        self._domains = _rapl_domains()
        self._start_uj: dict[Path, int | None] = {}
        self.energy_joules: float | None = None
        self.wall_seconds = 0.0
        self.cpu_seconds = 0.0
        self.peak_rss_bytes = 0

    def __enter__(self) -> ResourceMeter:
        self._t0 = time.monotonic()
        self._c0 = time.process_time()
        self._start_uj = {d: _read_uj(d) for d in self._domains}
        return self

    def __exit__(self, *exc: object) -> None:
        self.wall_seconds = time.monotonic() - self._t0
        self.cpu_seconds = time.process_time() - self._c0
        # ru_maxrss is kilobytes on Linux; children included so a forked dataloader counts.
        rss = max(
            resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss,
        )
        self.peak_rss_bytes = rss * 1024
        total = 0.0
        measured = bool(self._domains)
        for d, start in self._start_uj.items():
            end = _read_uj(d)
            if start is None or end is None:
                measured = False
                break
            if end < start:  # counter wrapped
                try:
                    end += int((d / "max_energy_range_uj").read_text())
                except (OSError, ValueError):
                    measured = False
                    break
            total += (end - start) / 1e6
        self.energy_joules = total if measured else None

    @property
    def energy_measured(self) -> bool:
        return self.energy_joules is not None

    def metrics(self) -> dict[str, float]:
        m = {
            "resource.wall_seconds": self.wall_seconds,
            "resource.cpu_seconds": self.cpu_seconds,
            "resource.peak_rss_bytes": float(self.peak_rss_bytes),
        }
        if self.energy_joules is not None:
            m["resource.energy_joules"] = self.energy_joules
        return m

    def tags(self) -> dict[str, str]:
        return {
            "quollity.energy_measured": str(self.energy_measured).lower(),
            "quollity.energy_instrument": "rapl" if self.energy_measured else "none",
        }


def as_json(conditions: ExecutionConditions) -> str:
    return json.dumps(asdict(conditions), indent=2, sort_keys=True)
