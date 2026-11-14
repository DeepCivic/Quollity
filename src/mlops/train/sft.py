"""Supervised fine-tuning with a LoRA adapter: TRL + PEFT, recorded in MLflow.

The run records (decision 5): execution conditions, the DVC identity of the dataset, the
resolved config, the base model as an external LoggedModel (kind=base) and the adapter as
a LoggedModel (kind=finetuned) whose parent is the base. Weights are loaded with
use_safetensors=True so no pickle is ever deserialised; the adapter is saved as safetensors.
"""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
from typing import Any

import mlflow
import yaml
from mlflow.entities import LoggedModelStatus

from mlops import data, provenance, tracking
from mlops.train import tooltemplate

LINEAGE_KIND = "mlops.lineage.kind"
LINEAGE_PARENT = "mlops.lineage.parent"

# MLflow rejects these in a LoggedModel name; HF ids contain '/' and often '.'.
_BANNED = str.maketrans({c: "-" for c in "/:.%\"'"})


def model_name(prefix: str, model_id: str) -> str:
    return f"{prefix}-{model_id.split('/')[-1]}".translate(_BANNED)


def load_config(path: str | Path) -> dict[str, Any]:
    cfg = yaml.safe_load(Path(path).read_text())
    for key in ("experiment", "model", "dataset", "lora", "training", "output_dir"):
        if key not in cfg:
            raise ValueError(f"{path}: missing top-level key {key!r}")
    cfg.setdefault("device", "cpu")
    cfg["dataset"].setdefault("allow_untracked", False)
    cfg["model"].setdefault("revision", "main")
    return cfg


def _flatten(d: dict[str, Any], prefix: str = "") -> dict[str, str]:
    out: dict[str, str] = {}
    for k, v in d.items():
        key = f"{prefix}{k}"
        if isinstance(v, dict):
            out.update(_flatten(v, key + "."))
        else:
            out[key] = str(v)[:500]
    return out


def run(config_path: str | Path) -> str:
    """Train per *config_path*; return the MLflow run id."""
    # Heavy imports stay here so `mlops --versions` works without the train extra.
    import torch
    from datasets import load_dataset
    from peft import LoraConfig
    from transformers import AutoModelForCausalLM, AutoTokenizer
    from trl import SFTConfig, SFTTrainer

    cfg = load_config(config_path)
    tracking.configure()
    mlflow.set_experiment(cfg["experiment"])

    ds_cfg = cfg["dataset"]
    identity = data.resolve_or_hash(ds_cfg["path"], allow_untracked=ds_cfg["allow_untracked"])
    dataset = load_dataset("json", data_files=str(ds_cfg["path"]), split="train")

    model_id, revision = cfg["model"]["id"], cfg["model"]["revision"]
    device = cfg["device"]
    dtype = torch.bfloat16 if cfg["training"].get("bf16") else torch.float32
    tokenizer = AutoTokenizer.from_pretrained(model_id, revision=revision)
    if cfg["model"].get("chat_template"):
        # For a model whose own template has no tool support; saved with the adapter's tokenizer.
        tokenizer.chat_template = Path(cfg["model"]["chat_template"]).read_text()
    # Before the model is loaded or a run is opened: a template that drops tool calls fails here, loudly.
    tool_status = tooltemplate.preflight(
        lambda msgs, tools: tokenizer.apply_chat_template(msgs, tools=tools, tokenize=False), dataset,
        count_tokens=lambda text: len(tokenizer(text, add_special_tokens=False)["input_ids"]),
        max_length=cfg["training"]["max_length"])
    model = AutoModelForCausalLM.from_pretrained(
        model_id, revision=revision, dtype=dtype, use_safetensors=True
    )

    lora = cfg["lora"]
    peft_config = LoraConfig(
        r=lora["r"],
        lora_alpha=lora["alpha"],
        lora_dropout=lora.get("dropout", 0.0),
        target_modules=lora["target_modules"],
        task_type="CAUSAL_LM",
    )
    out_dir = Path(cfg["output_dir"])
    tr = cfg["training"]
    args = SFTConfig(
        output_dir=str(out_dir / "trainer"),
        max_steps=tr["max_steps"],
        per_device_train_batch_size=tr["per_device_train_batch_size"],
        learning_rate=tr["learning_rate"],
        max_length=tr["max_length"],
        seed=tr.get("seed", 0),
        bf16=bool(tr.get("bf16", False)),
        use_cpu=(device == "cpu"),
        logging_steps=tr.get("logging_steps", 1),
        save_strategy="no",
        report_to=["mlflow"],
        dataloader_num_workers=0,
        # Off by default: the loss then covers the whole sequence, tool results included, which teaches a
        # model to write tool results. Turn it on for a model whose template TRL can mask (docs/training.md).
        assistant_only_loss=bool(tr.get("assistant_only_loss", False)),
    )

    with mlflow.start_run(run_name=cfg.get("run_name")) as active:
        provenance.log_execution_conditions()
        data.log_dataset_identity(identity, context="training")
        mlflow.log_params(_flatten(cfg, "cfg."))
        mlflow.log_dict(cfg, "config/train.yaml")
        mlflow.set_tags({
            "mlops.chat_template.tools": tool_status,  # verified | not_applicable (no tool content in the data)
            "mlops.chat_template.sha256": hashlib.sha256((tokenizer.chat_template or "").encode()).hexdigest(),
            "mlops.train.assistant_only_loss": str(bool(tr.get("assistant_only_loss", False))).lower(),
        })

        base = mlflow.create_external_model(
            name=model_name("base", model_id),
            model_type="hf-causal-lm",
            tags={
                LINEAGE_KIND: "base",
                LINEAGE_PARENT: "",
                "mlops.hf.id": model_id,
                "mlops.hf.revision": revision,
            },
        )

        with provenance.ResourceMeter() as meter:
            trainer = SFTTrainer(
                model=model,
                args=args,
                train_dataset=dataset,
                processing_class=tokenizer,
                peft_config=peft_config,
            )
            trainer.train()
        mlflow.log_metrics(meter.metrics())
        mlflow.set_tags(meter.tags())

        adapter_dir = out_dir / "adapter"
        trainer.save_model(str(adapter_dir))  # PEFT writes adapter_model.safetensors
        tokenizer.save_pretrained(str(adapter_dir))
        # The Trainer also drops training_args.bin, a torch.save pickle. The config is
        # already in the record as YAML and params, so the pickle never enters the model.
        (adapter_dir / "training_args.bin").unlink(missing_ok=True)

        adapter = mlflow.initialize_logged_model(
            name=model_name(cfg.get("run_name") or "sft", model_id),
            model_type="peft-lora-adapter",
            tags={
                LINEAGE_KIND: "finetuned",
                LINEAGE_PARENT: base.model_id,
                "mlops.hf.base_id": model_id,
                "mlops.hf.base_revision": revision,
                "mlops.dataset.hash": identity.to_tags()["mlops.dataset.hash"],
            },
        )
        mlflow.MlflowClient().log_model_artifacts(adapter.model_id, str(adapter_dir))
        mlflow.finalize_logged_model(adapter.model_id, LoggedModelStatus.READY)
        mlflow.set_tags({"mlops.model_id": adapter.model_id, "mlops.base_model_id": base.model_id})
        print(f"run_id={active.info.run_id} model_id={adapter.model_id} base_model_id={base.model_id}")
        return active.info.run_id


def register(subparsers: argparse._SubParsersAction, name: str) -> None:
    p = subparsers.add_parser(name, help="LoRA fine-tune per a YAML config; records to MLflow")
    p.add_argument("--config", required=True, help="path to a training config (see train/configs/example.yaml)")
    p.set_defaults(func=lambda a: run(a.config))
