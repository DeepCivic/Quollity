"""`quollity quantise`: a Hugging Face model directory -> a quantised GGUF, recorded as a LoggedModel.

The quantised model is a LoggedModel with quollity.lineage.kind=quantised whose parent is the
model whose weights went in (the adapter id from a merge, or a base id). The run records
the method, the llama.cpp build, the GGUF's sha256 and size, resource use, and execution
conditions, so "which quantisation of which model" is never ambiguous (decision 5).
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import mlflow
from mlflow.entities import LoggedModelStatus

from quollity import provenance, tracking
from quollity.quant import llamacpp
from quollity.train.sft import LINEAGE_KIND, LINEAGE_PARENT, model_name

DEFAULT_EXPERIMENT = "quantise"


def parent_from_dir(hf_dir: Path) -> str | None:
    """`quollity merge` leaves quollity-merge.json naming the adapter; use it when no parent is given."""
    f = hf_dir / "quollity-merge.json"
    if f.is_file():
        return json.loads(f.read_text()).get("mlflow_model_id")
    return None


def log_quantised_model(
    *, gguf: Path, method: str, parent: str | None, source_dir: Path, build: dict[str, Any], upload: bool = True,
    name: str | None = None,
) -> str:
    """Create the quantised LoggedModel on the active run; return its id."""
    digest = llamacpp._sha256(gguf)
    tags = {
        LINEAGE_KIND: "quantised",
        LINEAGE_PARENT: parent or "",
        "quollity.quant.method": method,
        "quollity.quant.runtime": build.get("runtime", "llama.cpp"),
        "quollity.quant.build": str(build.get("tag")),
        "quollity.quant.build_commit": str(build.get("commit")),
        "quollity.quant.source_dir": str(source_dir),
        "quollity.gguf.sha256": digest,
        "quollity.gguf.bytes": str(gguf.stat().st_size),
        "quollity.gguf.path": str(gguf),
    }
    if parent:
        try:
            ptags = mlflow.get_logged_model(parent).tags or {}
            for k in ("quollity.hf.id", "quollity.hf.base_id", "quollity.dataset.hash"):
                if k in ptags:
                    tags[k] = ptags[k]
        except Exception:  # noqa: BLE001 - a parent that no longer resolves is still recorded by id
            tags["quollity.lineage.parent_unresolved"] = "true"
    lm = mlflow.initialize_logged_model(name=name or model_name(method.lower(), source_dir.name), model_type="gguf", tags=tags)
    if upload:
        _upload_single(lm.model_id, gguf)
    mlflow.finalize_logged_model(lm.model_id, LoggedModelStatus.READY)
    return lm.model_id


def _upload_single(model_id: str, gguf: Path) -> None:
    """log_model_artifacts takes a directory; stage the one file in a temp dir."""
    import shutil
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        shutil.copy2(gguf, Path(d) / gguf.name)
        mlflow.MlflowClient().log_model_artifacts(model_id, d)


def quantise(
    *, model_path: str, method: str, out: str, parent: str | None = None, experiment: str = DEFAULT_EXPERIMENT,
    outtype: str = "f16", threads: int | None = None, upload: bool = True, run_name: str | None = None,
) -> str:
    spec = llamacpp.fetch()
    hf_dir = Path(model_path)
    if not (hf_dir / "config.json").is_file():
        raise FileNotFoundError(f"{hf_dir}: not a Hugging Face model directory (no config.json)")
    if list(hf_dir.glob("*.bin")) and not list(hf_dir.glob("*.safetensors")):
        raise ValueError(f"{hf_dir}: only pickle (.bin) weights; refusing. Save the model as safetensors first.")
    if method not in spec.methods:
        print(f"note: {method} is not in the documented methods {spec.methods}; passing it to llama-quantize as given")
    parent = parent or parent_from_dir(hf_dir)
    out_dir = Path(out)
    out_dir.mkdir(parents=True, exist_ok=True)
    intermediate = out_dir / f"model-{outtype}.gguf"
    quantised = out_dir / f"model-{method}.gguf"

    tracking.configure()
    mlflow.set_experiment(experiment)
    with mlflow.start_run(run_name=run_name or f"quantise-{method}-{hf_dir.name}") as run:
        provenance.log_execution_conditions()
        mlflow.log_params({"method": method, "outtype": outtype, "model_path": str(hf_dir), "parent": parent or "", **{f"llamacpp.{k}": v for k, v in spec.record().items()}})
        with provenance.ResourceMeter() as meter:
            if not intermediate.is_file():
                llamacpp.convert(spec, hf_dir, intermediate, outtype=outtype)
            llamacpp.quantize(spec, intermediate, quantised, method, threads=threads)
        mlflow.log_metrics(meter.metrics())
        mlflow.set_tags(meter.tags())
        mlflow.log_metrics({"gguf.bytes": float(quantised.stat().st_size), "gguf.intermediate_bytes": float(intermediate.stat().st_size)})
        model_id = log_quantised_model(gguf=quantised, method=method, parent=parent, source_dir=hf_dir, build=spec.record(), upload=upload)
        mlflow.set_tags({"quollity.model_id": model_id, "quollity.parent_model_id": parent or ""})
        (out_dir / "quollity-quantise.json").write_text(json.dumps({
            "mlflow_model_id": model_id, "parent_model_id": parent, "method": method, "gguf": str(quantised),
            "llamacpp": spec.record(), "quantised_at": datetime.now(timezone.utc).isoformat(), "run_id": run.info.run_id,
        }, indent=2))
        print(f"run_id={run.info.run_id} model_id={model_id} gguf={quantised} ({quantised.stat().st_size / 1e6:.1f} MB)")
        print(f"serve with:    quollity serve --model-id {model_id} --alias {hf_dir.name}-{method}")
        print(f"evaluate with: quollity eval --model openai-api/llamacpp/{hf_dir.name}-{method} --mlflow-model-id {model_id} ...")
        return model_id


def register(subparsers: argparse._SubParsersAction, name: str) -> None:
    p = subparsers.add_parser(name, help="quantise a HF model directory to GGUF with llama.cpp; record lineage in MLflow")
    p.add_argument("--model-path", help="HF model directory (safetensors), e.g. a `quollity merge` output")
    p.add_argument("--method", default="Q8_0", help="llama-quantize type, e.g. Q8_0, Q4_K_M")
    p.add_argument("--out", help="output directory (gitignored under runs/)")
    p.add_argument("--parent", default=None, help="LoggedModel id the weights came from (default: from quollity-merge.json)")
    p.add_argument("--experiment", default=DEFAULT_EXPERIMENT)
    p.add_argument("--outtype", default="f16", help="intermediate GGUF precision: f16 | bf16 | f32")
    p.add_argument("--threads", type=int, default=None)
    p.add_argument("--no-upload", action="store_true", help="record the GGUF's path and sha256 only; do not copy it into MLflow")
    p.add_argument("--fetch-only", action="store_true", help="download and verify the pinned llama.cpp build, then exit")

    def run(a: argparse.Namespace):
        if a.fetch_only:
            spec = llamacpp.fetch()
            print(f"llama.cpp {spec.tag} ({spec.commit[:12]}): binaries, source and converter env ready under tools/llama.cpp/")
            return 0
        if not a.model_path or not a.out:
            raise SystemExit("--model-path and --out are required (or --fetch-only)")
        return quantise(model_path=a.model_path, method=a.method, out=a.out, parent=a.parent, experiment=a.experiment,
                        outtype=a.outtype, threads=a.threads, upload=not a.no_upload) and 0

    p.set_defaults(func=run)
