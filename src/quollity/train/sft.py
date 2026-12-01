"""Supervised fine-tuning with a LoRA adapter: TRL + PEFT, recorded in MLflow.

The run records (decision 5): execution conditions, the DVC identity of the dataset, the
resolved config, the base model as an external LoggedModel (kind=base) and the adapter as
a LoggedModel (kind=finetuned) whose parent is the base. Weights are loaded with
use_safetensors=True so no pickle is ever deserialised; the adapter is saved as safetensors.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

import mlflow
import yaml
from mlflow.entities import LoggedModelStatus

from quollity import data, provenance, tracking
from quollity.train import tooltemplate

LINEAGE_KIND = "quollity.lineage.kind"
LINEAGE_PARENT = "quollity.lineage.parent"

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


def quantization_config(cfg: dict[str, Any], dtype: Any) -> Any:
    """BitsAndBytesConfig for model.load_in_4bit (QLoRA, the round's method), else None.

    NF4 with the training dtype as compute dtype. On 2026-11-15 a 4-bit Phi-4-mini load and LoRA backward ran on
    this CPU-only host with bitsandbytes 0.50.2 (docs/handoff-phi-test-epoch.md). bitsandbytes is imported by
    transformers at load time, not here, so a missing package fails at from_pretrained with its own message."""
    if not cfg["model"].get("load_in_4bit"):
        return None
    from transformers import BitsAndBytesConfig

    return BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_compute_dtype=dtype)


def weights_identity(model_id: str, expected: dict[str, str] | None = None) -> dict[str, str]:
    """sha256 of each *.safetensors file of a local model directory, checked against *expected* if given.

    A local copy has no commit on disk, so the run records what was actually loaded. On 2026-11-15 the local
    Phi-4-mini copy had one weight shard of the right size whose sha256 matched no Hub commit: a corrupt copy
    loads and trains without any error, and only a hash shows it. Empty for a Hub id (the revision pins it)."""
    d = Path(model_id)
    if not d.is_dir():
        return {}
    got: dict[str, str] = {}
    for f in sorted(d.glob("*.safetensors")):
        h = hashlib.sha256()
        with open(f, "rb") as fh:
            for block in iter(lambda: fh.read(1 << 24), b""):
                h.update(block)
        got[f.name] = h.hexdigest()
    wrong = {k: v for k, v in (expected or {}).items() if got.get(k) != v}
    if wrong:
        raise ValueError(f"{model_id}: weight files do not match model.weights_sha256 ({', '.join(sorted(wrong))}). "
                         "The local copy is not the release the config pins; re-download it.")
    return got


def _flatten(d: dict[str, Any], prefix: str = "") -> dict[str, str]:
    out: dict[str, str] = {}
    for k, v in d.items():
        key = f"{prefix}{k}"
        if isinstance(v, dict):
            out.update(_flatten(v, key + "."))
        else:
            out[key] = str(v)[:500]
    return out


def run(config_path: str | Path, max_steps: int | None = None, device: str | None = None) -> str:
    """Train per *config_path*; return the MLflow run id. *max_steps* overrides the config (a short proof run);
    *device* overrides `device`, so one committed config serves the CPU host and a cloud GPU job."""
    # Heavy imports stay here so `quollity --versions` works without the train extra.
    import torch
    from datasets import load_dataset
    from peft import LoraConfig
    from transformers import AutoModelForCausalLM, AutoTokenizer
    from trl import SFTConfig, SFTTrainer

    cfg = load_config(config_path)
    if max_steps is not None:
        # Recorded in cfg.* and as a tag, so a proof run is never mistaken for the configured one.
        cfg["training"]["max_steps"] = max_steps
    device_override = device  # `device` is rebound to the resolved value below
    if device_override is not None:
        # Same rule: cfg.device in the record is what ran, the tag says it was not the file's value.
        cfg["device"] = device_override
    tracking.configure()
    mlflow.set_experiment(cfg["experiment"])

    ds_cfg = cfg["dataset"]
    identity = data.resolve_or_hash(ds_cfg["path"], allow_untracked=ds_cfg["allow_untracked"])
    dataset = load_dataset("json", data_files=str(ds_cfg["path"]), split="train")

    model_id, revision = cfg["model"]["id"], cfg["model"]["revision"]
    # Before the tokenizer or model is loaded, so a wrong copy stops the run first.
    weights = weights_identity(model_id, cfg["model"].get("weights_sha256"))
    hub = cfg["model"].get("hub") or {}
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
    quant = quantization_config(cfg, dtype)
    if quant is None:
        model = AutoModelForCausalLM.from_pretrained(
            model_id, revision=revision, dtype=dtype, use_safetensors=True
        )
    else:
        from peft import prepare_model_for_kbit_training

        # bitsandbytes places weights at load time, so the device is fixed here rather than by the Trainer.
        model = AutoModelForCausalLM.from_pretrained(
            model_id, revision=revision, dtype=dtype, use_safetensors=True,
            quantization_config=quant, device_map={"": device},
        )
        # PEFT's default turns gradient checkpointing on; keep it off unless the config asks for it.
        model = prepare_model_for_kbit_training(
            model, use_gradient_checkpointing=bool(cfg["training"].get("gradient_checkpointing", False)))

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
        # A set max_steps wins over epochs (HF Trainer rule); leave it out to train num_train_epochs passes.
        max_steps=tr.get("max_steps", -1),
        num_train_epochs=tr.get("num_train_epochs", 1),
        per_device_train_batch_size=tr["per_device_train_batch_size"],
        learning_rate=tr["learning_rate"],
        max_length=tr["max_length"],
        seed=tr.get("seed", 0),
        bf16=bool(tr.get("bf16", False)),
        use_cpu=(device == "cpu"),
        logging_steps=tr.get("logging_steps", 1),
        gradient_checkpointing=bool(tr.get("gradient_checkpointing", False)),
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
            "quollity.chat_template.tools": tool_status,  # verified | not_applicable (no tool content in the data)
            "quollity.chat_template.sha256": hashlib.sha256((tokenizer.chat_template or "").encode()).hexdigest(),
            "quollity.train.assistant_only_loss": str(bool(tr.get("assistant_only_loss", False))).lower(),
            "quollity.train.method": "qlora-nf4" if quant is not None else "lora",
            "quollity.train.max_steps_override": str(max_steps) if max_steps is not None else "none",
            "quollity.train.device_override": device_override or "none",
        })
        if weights:
            mlflow.log_dict(weights, "model/weights_sha256.json")

        base = mlflow.create_external_model(
            name=model_name("base", model_id),
            model_type="hf-causal-lm",
            tags={
                LINEAGE_KIND: "base",
                LINEAGE_PARENT: "",
                "quollity.hf.id": hub.get("id", model_id),
                # A local directory has no revision of its own; the Hub commit its files were matched to does.
                "quollity.hf.revision": hub.get("commit", revision),
                "quollity.hf.local_path": model_id if weights else "",
                "quollity.weights.sha256": hashlib.sha256(json.dumps(weights, sort_keys=True).encode()).hexdigest() if weights else "",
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
                "quollity.hf.base_id": model_id,
                "quollity.hf.base_revision": hub.get("commit", revision),
                "quollity.dataset.hash": identity.to_tags()["quollity.dataset.hash"],
            },
        )
        mlflow.MlflowClient().log_model_artifacts(adapter.model_id, str(adapter_dir))
        mlflow.finalize_logged_model(adapter.model_id, LoggedModelStatus.READY)
        mlflow.set_tags({"quollity.model_id": adapter.model_id, "quollity.base_model_id": base.model_id})
        print(f"run_id={active.info.run_id} model_id={adapter.model_id} base_model_id={base.model_id}")
        return active.info.run_id


def register(subparsers: argparse._SubParsersAction, name: str) -> None:
    p = subparsers.add_parser(name, help="LoRA fine-tune per a YAML config; records to MLflow")
    p.add_argument("--config", required=True, help="path to a training config (see train/configs/example.yaml)")
    p.add_argument("--max-steps", type=int, default=None, help="override training.max_steps (a short proof run); the config is unchanged")
    p.add_argument("--device", default=None, help="override `device` (e.g. cuda in a cloud GPU job); the config is unchanged")
    p.set_defaults(func=lambda a: run(a.config, max_steps=a.max_steps, device=a.device))
