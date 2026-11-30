"""Energy and memory instruments, and a background sampler for a block of work.

RAPL (Intel and AMD package counters under /sys/class/powercap) is the one instrument
wired; it is root-only on most distributions since the PLATYPUS side-channel fix, so the
common state is "present, unreadable", and `quollity energy` says how to open it. NVML for
GPU energy is read when the `pynvml` module happens to be importable; it is not a
dependency of this repo. Decision 5: when nothing is readable, energy is recorded as not
measured, never as zero.
"""

from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from quollity import provenance

UDEV_RULE = 'SUBSYSTEM=="powercap", KERNEL=="intel-rapl:*", RUN+="/bin/chmod o+r /sys%p/energy_uj"'


@dataclass
class Instrument:
    name: str
    present: bool
    readable: bool
    detail: str
    fix: str | None = None


def rapl_instrument() -> Instrument:
    domains = provenance._rapl_domains()
    if not domains:
        return Instrument("rapl", False, False, "no /sys/class/powercap/intel-rapl:* domain with energy_uj",
                          "load the intel_rapl_common / intel_rapl_msr modules, or the CPU exposes no RAPL")
    unreadable = [d for d in domains if provenance._read_uj(d) is None]
    names = []
    for d in domains:
        try:
            names.append(f"{d.name}={(d / 'name').read_text().strip()}")
        except OSError:
            names.append(d.name)
    if unreadable:
        return Instrument(
            "rapl", True, False, f"{len(domains)} domain(s) present ({', '.join(names)}); energy_uj is not readable by this user",
            "until reboot: sudo chmod o+r /sys/class/powercap/intel-rapl:*/energy_uj\n"
            f"persistent: echo '{UDEV_RULE}' | sudo tee /etc/udev/rules.d/90-rapl-readable.rules && sudo udevadm trigger -s powercap\n"
            "(RAPL counters were made root-only because of the PLATYPUS side channel; opening them is a choice for a lab machine)",
        )
    return Instrument("rapl", True, True, f"{len(domains)} domain(s) readable ({', '.join(names)})")


def nvml_instrument() -> Instrument:
    try:
        import pynvml  # type: ignore[import-not-found]
    except ImportError:
        return Instrument("nvml", False, False, "pynvml not importable (not a dependency of this repo)",
                          "a GPU target would add nvidia-ml-py as a pinned extra; not wired while the milestone is CPU-only")
    try:
        pynvml.nvmlInit()
        n = pynvml.nvmlDeviceGetCount()
        pynvml.nvmlShutdown()
    except Exception as e:  # noqa: BLE001 - any NVML failure means "not readable"
        return Instrument("nvml", True, False, f"NVML present but failed: {e}")
    return Instrument("nvml", True, n > 0, f"{n} GPU(s)")


def instruments() -> list[Instrument]:
    return [rapl_instrument(), nvml_instrument()]


# --- sampler --------------------------------------------------------------------------------

def _rss_bytes(pid: int) -> tuple[int | None, int | None]:
    """(current VmRSS, lifetime peak VmHWM) of a process in bytes, from /proc."""
    try:
        text = Path(f"/proc/{pid}/status").read_text()
    except OSError:
        return None, None
    vals: dict[str, int] = {}
    for line in text.splitlines():
        if line.startswith(("VmRSS:", "VmHWM:")):
            vals[line.split(":")[0]] = int(line.split()[1]) * 1024
    return vals.get("VmRSS"), vals.get("VmHWM")


@dataclass
class EnergySampler:
    """Sample RAPL (and NVML if importable) every *interval* seconds while running.

    `joules` is the energy over the sampled window or None when no instrument was
    readable. With *pid*, the process's RSS is sampled too and its lifetime peak read at
    the end, which for a model server includes loading the weights.
    """

    interval: float = 0.5
    pid: int | None = None
    samples: list[dict[str, Any]] = field(default_factory=list)
    joules: float | None = None
    gpu_joules: float | None = None
    peak_rss_bytes: int | None = None
    wall_seconds: float = 0.0
    instrument: str = "none"

    def __post_init__(self) -> None:
        self._domains = provenance._rapl_domains()
        self._readable = bool(self._domains) and all(provenance._read_uj(d) is not None for d in self._domains)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._nvml = None
        try:
            import pynvml  # type: ignore[import-not-found]

            pynvml.nvmlInit()
            self._nvml = pynvml
            self._handles = [pynvml.nvmlDeviceGetHandleByIndex(i) for i in range(pynvml.nvmlDeviceGetCount())]
        except Exception:  # noqa: BLE001
            self._nvml = None
            self._handles = []

    def _read(self) -> dict[str, Any]:
        s: dict[str, Any] = {"t": time.monotonic()}
        if self._readable:
            s["rapl_uj"] = {d.name: provenance._read_uj(d) for d in self._domains}
        if self._nvml and self._handles:
            try:
                s["nvml_mj"] = [self._nvml.nvmlDeviceGetTotalEnergyConsumption(h) for h in self._handles]
            except Exception:  # noqa: BLE001 - not every GPU supports the energy counter
                pass
        if self.pid:
            s["rss"], _ = _rss_bytes(self.pid)
        return s

    def _loop(self) -> None:
        while not self._stop.wait(self.interval):
            self.samples.append(self._read())

    def start(self) -> EnergySampler:
        self.samples = [self._read()]
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> EnergySampler:
        self._stop.set()
        if self._thread:
            self._thread.join()
        self.samples.append(self._read())
        first, last = self.samples[0], self.samples[-1]
        self.wall_seconds = last["t"] - first["t"]
        if self._readable and "rapl_uj" in first and "rapl_uj" in last:
            total = 0.0
            ok = True
            for d in self._domains:
                a, b = first["rapl_uj"].get(d.name), last["rapl_uj"].get(d.name)
                if a is None or b is None:
                    ok = False
                    break
                if b < a:
                    try:
                        b += int((d / "max_energy_range_uj").read_text())
                    except (OSError, ValueError):
                        ok = False
                        break
                total += (b - a) / 1e6
            if ok:
                self.joules = total
                self.instrument = "rapl"
        if "nvml_mj" in first and "nvml_mj" in last:
            self.gpu_joules = sum((b - a) / 1e3 for a, b in zip(first["nvml_mj"], last["nvml_mj"]))
            self.instrument = "rapl+nvml" if self.joules is not None else "nvml"
        if self.pid:
            _, self.peak_rss_bytes = _rss_bytes(self.pid)
        if self._nvml:
            try:
                self._nvml.nvmlShutdown()
            except Exception:  # noqa: BLE001
                pass
        return self

    def __enter__(self) -> EnergySampler:
        return self.start()

    def __exit__(self, *exc: object) -> None:
        self.stop()

    @property
    def measured(self) -> bool:
        return self.joules is not None or self.gpu_joules is not None

    def metrics(self, prefix: str = "resource.") -> dict[str, float]:
        m: dict[str, float] = {f"{prefix}sampled_seconds": self.wall_seconds}
        if self.joules is not None:
            m[f"{prefix}energy_joules"] = self.joules
            if self.wall_seconds > 0:
                m[f"{prefix}power_watts_avg"] = self.joules / self.wall_seconds
        if self.gpu_joules is not None:
            m[f"{prefix}gpu_energy_joules"] = self.gpu_joules
        if self.peak_rss_bytes is not None:
            m[f"{prefix}server_peak_rss_bytes"] = float(self.peak_rss_bytes)
        return m

    def tags(self) -> dict[str, str]:
        return {"quollity.energy_measured": str(self.measured).lower(), "quollity.energy_instrument": self.instrument}

    def dump(self, path: Path) -> Path:
        path.write_text(json.dumps({"interval": self.interval, "pid": self.pid, "samples": self.samples, "joules": self.joules,
                                    "gpu_joules": self.gpu_joules, "peak_rss_bytes": self.peak_rss_bytes}, indent=1))
        return path


def report() -> str:
    lines = []
    for i in instruments():
        state = "readable" if i.readable else ("present, not readable" if i.present else "absent")
        lines.append(f"{i.name}: {state}. {i.detail}")
        if i.fix and not i.readable:
            lines.append("  to enable: " + i.fix.replace("\n", "\n             "))
    lines.append(f"user: uid {os.getuid()}; a run on this machine records energy_measured={'true' if any(i.readable for i in instruments()) else 'false'}")
    return "\n".join(lines)


def register(subparsers, name: str) -> None:
    p = subparsers.add_parser(name, help="which energy instruments this machine exposes, and how to open them")
    p.set_defaults(func=lambda a: print(report()) or 0)
