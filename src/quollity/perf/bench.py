"""`quollity perf`: GenAI-Perf against a served model, with energy and memory sampled alongside.

Records the review's minimum measures on one MLflow run: TTFT, inter-token latency,
request latency (p95), throughput, peak server memory, and joules per generated token
when an energy instrument is readable. Joules per successful task is the evaluation's
number (`quollity eval` records it), because success is defined there.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import mlflow

from quollity import provenance, tracking
from quollity.perf import energy, genai_perf
from quollity.quant import serve

DEFAULT_EXPERIMENT = "perf"


def _from_state(port: int) -> dict[str, Any]:
    return serve.read_state(port) or {}


def _tokenizer_for(model_id: str | None) -> str | None:
    """A quantised model's source HF directory holds the tokenizer genai-perf should count with."""
    if not model_id:
        return None
    try:
        tags = mlflow.get_logged_model(model_id).tags or {}
    except Exception:  # noqa: BLE001
        return None
    src = tags.get("quollity.quant.source_dir")
    return src if src and Path(src).is_dir() else tags.get("quollity.hf.base_id") or tags.get("quollity.hf.id")


def bench(
    *, url: str | None, port: int, model: str | None, tokenizer: str | None, mlflow_model_id: str | None,
    server_pid: int | None, concurrency: int, requests: int, warmup: int, isl: int, osl: int, streaming: bool,
    seed: int, experiment: str, artifact_dir: str | None, extra: list[str] | None = None, run_name: str | None = None,
) -> str:
    tracking.configure()
    state = _from_state(port)
    model = model or state.get("alias")
    mlflow_model_id = mlflow_model_id or state.get("model_id")
    server_pid = server_pid or state.get("pid")
    tokenizer = tokenizer or _tokenizer_for(mlflow_model_id)
    if not model:
        raise SystemExit("--model is required (no runs/serve/<port>.json to read the alias from)")
    if not tokenizer:
        raise SystemExit("--tokenizer is required: an HF id or directory whose tokenizer matches the served model")
    url = url or f"http://127.0.0.1:{port}"
    art = Path(artifact_dir or f"runs/perf/{model}-c{concurrency}")
    art.mkdir(parents=True, exist_ok=True)
    cmd = genai_perf.profile_command(
        url=url, model=model, tokenizer=tokenizer, artifact_dir=art, concurrency=concurrency, requests=requests,
        warmup=warmup, isl=isl, osl=osl, streaming=streaming, seed=seed, extra=extra,
    )
    mlflow.set_experiment(experiment)
    with mlflow.start_run(run_name=run_name or f"perf-{model}-c{concurrency}") as run:
        provenance.log_execution_conditions()
        mlflow.log_params({
            "url": url, "model": model, "tokenizer": tokenizer, "concurrency": concurrency, "requests": requests,
            "warmup": warmup, "isl": isl, "osl": osl, "streaming": streaming, "seed": seed, "tool": genai_perf.PIN,
            "server_pid": server_pid or "", "server_build": json.dumps(state.get("build") or {}),
        })
        sampler = energy.EnergySampler(pid=server_pid).start()
        try:
            export = genai_perf.run_profile(cmd, art)
        finally:
            sampler.stop()
        metrics, _config = genai_perf.parse_export(export)
        metrics.update(sampler.metrics())
        n_out = metrics.get("perf.osl_tokens_avg", 0.0) * metrics.get("perf.request_count_avg", 0.0)
        if sampler.joules is not None and n_out > 0:
            metrics["perf.joules_per_output_token"] = sampler.joules / n_out
        if sampler.gpu_joules is not None and n_out > 0:
            metrics["perf.gpu_joules_per_output_token"] = sampler.gpu_joules / n_out
        mlflow.log_metrics(metrics)
        tags = {**sampler.tags(), "quollity.perf.model": model, "quollity.perf.url": url}
        if mlflow_model_id:
            tags["quollity.model_id"] = mlflow_model_id
        mlflow.set_tags(tags)
        mlflow.log_artifacts(str(export.parent), artifact_path="perf")
        mlflow.log_artifact(str(sampler.dump(art / "energy_samples.json")), artifact_path="perf")
        print(f"run_id={run.info.run_id} model={model} concurrency={concurrency} requests={requests}")
        for k in ("perf.ttft_ms_avg", "perf.ttft_ms_p95", "perf.itl_ms_avg", "perf.request_latency_ms_p95",
                  "perf.output_token_throughput_tps_avg", "perf.request_throughput_rps_avg", "resource.server_peak_rss_bytes",
                  "resource.energy_joules", "perf.joules_per_output_token"):
            if k in metrics:
                print(f"  {k}: {metrics[k]:.4g}")
        if not sampler.measured:
            print("  energy: not measured (run `quollity energy` to see why)")
        return run.info.run_id


def register(subparsers: argparse._SubParsersAction, name: str) -> None:
    p = subparsers.add_parser(name, help="GenAI-Perf against a served model; energy and memory sampled alongside")
    p.add_argument("--url", default=None, help="server base URL without /v1 (default http://127.0.0.1:<port>)")
    p.add_argument("--port", type=int, default=8080, help="port of a `quollity serve` instance; its state file fills defaults")
    p.add_argument("--model", default=None, help="model name the server answers to (default: alias from the state file)")
    p.add_argument("--tokenizer", default=None, help="HF id or directory (default: the quantised model's source dir)")
    p.add_argument("--mlflow-model-id", default=None)
    p.add_argument("--server-pid", type=int, default=None, help="process to sample RSS from (default: from the state file)")
    p.add_argument("--concurrency", type=int, default=1)
    p.add_argument("--requests", type=int, default=20)
    p.add_argument("--warmup", type=int, default=2)
    p.add_argument("--isl", type=int, default=128, help="synthetic input length, tokens")
    p.add_argument("--osl", type=int, default=64, help="requested output length, tokens")
    p.add_argument("--no-streaming", action="store_true", help="non-streaming requests (no TTFT/ITL)")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--experiment", default=DEFAULT_EXPERIMENT)
    p.add_argument("--artifact-dir", default=None)
    p.add_argument("extra", nargs="*", help="extra genai-perf arguments after `--`")
    p.set_defaults(func=lambda a: bench(
        url=a.url, port=a.port, model=a.model, tokenizer=a.tokenizer, mlflow_model_id=a.mlflow_model_id, server_pid=a.server_pid,
        concurrency=a.concurrency, requests=a.requests, warmup=a.warmup, isl=a.isl, osl=a.osl, streaming=not a.no_streaming,
        seed=a.seed, experiment=a.experiment, artifact_dir=a.artifact_dir, extra=a.extra,
    ) and 0)

