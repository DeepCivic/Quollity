"""GenAI-Perf, installed as an isolated uv tool (decision 11 pattern), and its export parser.

genai-perf drives NVIDIA's perf_analyzer against an OpenAI-compatible endpoint and writes
profile_export_genai_perf.json with TTFT, inter-token latency, request latency,
throughput and sequence lengths. It is a heavy, GPU-vendor package; it never enters the
project environment. The tool env lives under .tools/ like the scanners.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from quollity.provenance import repo_root

PIN = "genai-perf==0.0.16"  # newest release on PyPI at least two weeks old on 2026-11-13
TOOLS_DIR = ".tools"
EXPORT_FILE = "profile_export_genai_perf.json"

# genai-perf stat -> (metric name, which percentiles to keep). Units are in the export.
_STATS = {
    "time_to_first_token": ("ttft_ms", ("avg", "p50", "p95", "p99")),
    "inter_token_latency": ("itl_ms", ("avg", "p50", "p95", "p99")),
    "request_latency": ("request_latency_ms", ("avg", "p50", "p95", "p99")),
    "output_token_throughput": ("output_token_throughput_tps", ("avg",)),
    "output_token_throughput_per_user": ("output_token_throughput_per_user_tps", ("avg", "p50")),
    "request_throughput": ("request_throughput_rps", ("avg",)),
    "output_sequence_length": ("osl_tokens", ("avg", "p50", "max")),
    "input_sequence_length": ("isl_tokens", ("avg",)),
    "request_count": ("request_count", ("avg",)),
}


def _tool_env() -> dict[str, str]:
    root = repo_root() or Path.cwd()
    env = dict(os.environ)
    env["UV_TOOL_DIR"] = str(root / TOOLS_DIR / "envs")
    env["UV_TOOL_BIN_DIR"] = str(root / TOOLS_DIR / "bin")
    return env


def _uv() -> str:
    found = shutil.which("uv") or str(Path.home() / ".local" / "bin" / "uv")
    if not Path(found).exists():
        raise FileNotFoundError("uv not found on PATH or in ~/.local/bin")
    return found


def ensure_tool() -> tuple[Path, Path]:
    """(genai-perf shim, the tool env's bin dir, which holds perf_analyzer). Installs if missing."""
    root = repo_root() or Path.cwd()
    shim = root / TOOLS_DIR / "bin" / "genai-perf"
    env_bin = root / TOOLS_DIR / "envs" / "genai-perf" / "bin"
    if not shim.exists() or not (env_bin / "perf_analyzer").exists():
        subprocess.run([_uv(), "tool", "install", PIN], env=_tool_env(), check=True)
    if not (env_bin / "perf_analyzer").exists():
        raise RuntimeError(f"{PIN} installed but perf_analyzer is missing from {env_bin}; the wheel is Linux x86_64 only")
    return shim, env_bin


def profile_command(
    *, url: str, model: str, tokenizer: str, artifact_dir: Path, concurrency: int, requests: int, warmup: int,
    isl: int, osl: int, streaming: bool, seed: int, extra: list[str] | None = None,
) -> list[str]:
    cmd = [
        "genai-perf", "profile", "-m", model, "--url", url, "--endpoint-type", "chat",
        "--request-count", str(requests), "--warmup-request-count", str(warmup), "--concurrency", str(concurrency),
        "--synthetic-input-tokens-mean", str(isl), "--synthetic-input-tokens-stddev", "0",
        "--output-tokens-mean", str(osl), "--tokenizer", tokenizer, "--artifact-dir", str(artifact_dir),
        "--random-seed", str(seed),
    ]
    if streaming:
        cmd.append("--streaming")
    return cmd + list(extra or [])


def run_profile(cmd: list[str], artifact_dir: Path) -> Path:
    """Run genai-perf (its perf_analyzer on PATH) and return the export JSON it wrote."""
    shim, env_bin = ensure_tool()
    env = dict(os.environ)
    env["PATH"] = f"{env_bin}:{env.get('PATH', '')}"
    subprocess.run([str(shim), *cmd[1:]], env=env, check=True)
    exports = sorted(artifact_dir.rglob(EXPORT_FILE))
    if not exports:
        raise RuntimeError(f"genai-perf wrote no {EXPORT_FILE} under {artifact_dir}")
    return exports[-1]


def parse_export(path: Path) -> tuple[dict[str, float], dict[str, Any]]:
    """Flat `perf.<name>_<stat>` metrics plus the input_config block."""
    doc = json.loads(Path(path).read_text())
    metrics: dict[str, float] = {}
    for key, (name, stats) in _STATS.items():
        block = doc.get(key)
        if not isinstance(block, dict):
            continue
        for st in stats:
            if st in block and isinstance(block[st], (int, float)):
                metrics[f"perf.{name}_{st}"] = float(block[st])
    return metrics, doc.get("input_config") or {}
