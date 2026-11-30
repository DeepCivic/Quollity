"""`quollity serve`: run the pinned llama-server on a GGUF so Inspect, GenAI-Perf and you can talk to it.

Foreground; Ctrl-C stops it. A state file under runs/serve/ names the pid, port, GGUF and
LoggedModel id so `quollity perf` can find the server process to measure, and the printed
environment lines are what Inspect's openai-api provider reads (LLAMACPP_BASE_URL,
LLAMACPP_API_KEY).
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import time
from pathlib import Path
from typing import Any

from quollity.quant import llamacpp

STATE_DIR = Path("runs/serve")
SERVICE = "llamacpp"  # Inspect model string: openai-api/llamacpp/<alias>


def state_path(port: int) -> Path:
    return STATE_DIR / f"{port}.json"


def write_state(port: int, **fields: Any) -> Path:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    p = state_path(port)
    p.write_text(json.dumps({"port": port, "started": time.time(), **fields}, indent=2))
    return p


def read_state(port: int) -> dict[str, Any] | None:
    p = state_path(port)
    return json.loads(p.read_text()) if p.is_file() else None


def resolve_gguf(gguf: str | None, model_id: str | None) -> tuple[Path, str | None]:
    if gguf:
        return Path(gguf), model_id
    if not model_id:
        raise SystemExit("give --gguf <file> or --model-id <quantised LoggedModel id>")
    import mlflow

    from quollity import tracking

    tracking.configure()
    lm = mlflow.get_logged_model(model_id)
    tags = lm.tags or {}
    if tags.get("quollity.lineage.kind") != "quantised":
        raise ValueError(f"{model_id} is {tags.get('quollity.lineage.kind')!r}, not a quantised model")
    local = tags.get("quollity.gguf.path")
    if local and Path(local).is_file() and llamacpp._sha256(Path(local)) == tags.get("quollity.gguf.sha256"):
        return Path(local), model_id
    d = Path(mlflow.artifacts.download_artifacts(f"models:/{model_id}"))
    files = sorted(d.glob("*.gguf"))
    if not files:
        raise FileNotFoundError(f"{model_id}: no .gguf artefact; it was logged with --no-upload and {local} is gone")
    return files[0], model_id


def env_lines(port: int, host: str = "127.0.0.1") -> list[str]:
    return [f"export {SERVICE.upper()}_BASE_URL=http://{host}:{port}/v1", f"export {SERVICE.upper()}_API_KEY=none"]


def serve(*, gguf: str | None, model_id: str | None, alias: str, port: int, ctx_size: int, threads: int | None, host: str, extra: list[str]) -> int:
    spec = llamacpp.load_spec()
    llamacpp.fetch_binaries(spec)
    path, model_id = resolve_gguf(gguf, model_id)
    cmd = llamacpp.server_command(spec, path, port=port, alias=alias, ctx_size=ctx_size, threads=threads, host=host, extra=extra)
    print("\n".join(env_lines(port, host)))
    print(f"quollity eval --model openai-api/{SERVICE}/{alias}" + (f" --mlflow-model-id {model_id}" if model_id else "") + " --dataset ... --servers ...")
    print(f"quollity perf --port {port} --model {alias}" + (f" --mlflow-model-id {model_id}" if model_id else ""))
    proc = subprocess.Popen(cmd, env=llamacpp.server_env())
    state = write_state(port, pid=proc.pid, alias=alias, gguf=str(path), model_id=model_id, host=host, build=spec.record())
    try:
        return proc.wait()
    except KeyboardInterrupt:
        proc.send_signal(signal.SIGINT)
        try:
            return proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
            return 130
    finally:
        state.unlink(missing_ok=True)


def register(subparsers: argparse._SubParsersAction, name: str) -> None:
    p = subparsers.add_parser(name, help="run llama-server on a GGUF (OpenAI-compatible, tool calling on)")
    p.add_argument("--gguf", default=None)
    p.add_argument("--model-id", default=None, help="quantised LoggedModel id; its GGUF is used (local path or MLflow copy)")
    p.add_argument("--alias", default="model", help="model name clients use; Inspect: openai-api/llamacpp/<alias>")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--ctx-size", type=int, default=4096)
    p.add_argument("--threads", type=int, default=None)
    p.add_argument("extra", nargs="*", help="extra llama-server arguments after `--`")
    p.set_defaults(func=lambda a: serve(gguf=a.gguf, model_id=a.model_id, alias=a.alias, port=a.port, ctx_size=a.ctx_size,
                                        threads=a.threads, host=a.host, extra=a.extra))
