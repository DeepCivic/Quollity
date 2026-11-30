"""`quollity merge`: turn a registered LoRA adapter into a full Hugging Face model directory.

Inspect's hf provider loads a model directory, not a PEFT adapter, so a fine-tuned model
is evaluated as base + adapter merged. The merged directory carries quollity-merge.json
naming the LoggedModel it came from, and `quollity eval --mlflow-model-id` puts that id in
the record. Base weights load with use_safetensors=True; the adapter is safetensors
(sft.py writes nothing else); the merge is saved as safetensors.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

import mlflow

from quollity import tracking


def merge(model_id: str, out: str) -> Path:
    import torch
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer

    tracking.configure()
    lm = mlflow.get_logged_model(model_id)
    tags = lm.tags or {}
    if tags.get("quollity.lineage.kind") != "finetuned":
        raise ValueError(f"{model_id} is {tags.get('quollity.lineage.kind')!r}, not a finetuned adapter")
    base_id, revision = tags["quollity.hf.base_id"], tags.get("quollity.hf.base_revision", "main")
    adapter_dir = mlflow.artifacts.download_artifacts(f"models:/{model_id}")
    if not (Path(adapter_dir) / "adapter_model.safetensors").is_file():
        raise ValueError(f"{model_id}: no adapter_model.safetensors; refusing a non-safetensors adapter")

    base = AutoModelForCausalLM.from_pretrained(base_id, revision=revision, dtype=torch.float32, use_safetensors=True)
    merged = PeftModel.from_pretrained(base, adapter_dir).merge_and_unload()
    out_dir = Path(out)
    merged.save_pretrained(out_dir, safe_serialization=True)
    AutoTokenizer.from_pretrained(adapter_dir).save_pretrained(out_dir)
    (out_dir / "quollity-merge.json").write_text(
        json.dumps(
            {
                "mlflow_model_id": model_id,
                "base_id": base_id,
                "base_revision": revision,
                "merged_at": datetime.now(timezone.utc).isoformat(),
            },
            indent=2,
        )
    )
    print(f"merged {model_id} onto {base_id}@{revision} -> {out_dir}")
    print(f"evaluate with: quollity eval --model hf/local -M model_path={out_dir} --mlflow-model-id {model_id} ...")
    return out_dir


def register(subparsers: argparse._SubParsersAction, name: str) -> None:
    p = subparsers.add_parser(name, help="merge a registered LoRA adapter into a full HF model directory")
    p.add_argument("--model-id", required=True, help="LoggedModel id of the adapter (run tag quollity.model_id)")
    p.add_argument("--out", required=True, help="output directory (gitignored under runs/)")
    p.set_defaults(func=lambda a: merge(a.model_id, a.out) and 0)
