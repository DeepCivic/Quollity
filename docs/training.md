# Training

`quollity train` runs a LoRA supervised fine-tune from a YAML config and leaves a record in
MLflow that answers "what exactly entered this experiment" (decision 5).

## Run

```sh
uv sync --extra train                 # once
cp src/quollity/train/configs/example.yaml my-run.yaml   # edit it
uv run quollity train --config my-run.yaml
uv run quollity train --config my-run.yaml --max-steps 2   # a short proof run; the config is unchanged
uv run mlflow ui --backend-store-uri sqlite:///mlflow.db
```

The record goes to `MLFLOW_TRACKING_URI` if set, otherwise `sqlite:///<repo>/mlflow.db`.
The file-based `./mlruns` store is refused by this MLflow build; use SQLite or a server.

## What the run records

| Where | What |
| :--- | :--- |
| Tags `quollity.env.*` | Git commit and dirtiness, `uv.lock` sha256, Python, CPU, GPUs, versions of every tracked package, the three vendored upstream SHAs |
| Artefact `provenance/execution_conditions.json` | The same, unflattened, plus OS and memory |
| Run input + tags `quollity.dataset.*` | The DVC hash from the dataset's `.dvc` sidecar. With `allow_untracked: true` (fixtures only) a sha256 and `quollity.dataset.tracking=none` instead |
| Params `cfg.*` + artefact `config/train.yaml` | The resolved config, every field |
| Metrics `train_loss`, `learning_rate`, ... | From the Trainer's MLflow reporter |
| Metrics `resource.*` + tags `quollity.energy_*` | Wall-clock, CPU seconds, peak RSS; RAPL joules when `/sys/class/powercap` is readable, else `energy_measured=false` |
| LoggedModel `base:<name>` | External model, `quollity.lineage.kind=base`, HF id and revision (for a local directory: `model.hub.id` and `model.hub.commit`, plus `quollity.weights.sha256`) |
| Artefact `model/weights_sha256.json` | For a local model directory: sha256 of each `*.safetensors` file |
| Tags `quollity.train.method`, `quollity.train.max_steps_override` | `lora` or `qlora-nf4`; the `--max-steps` value, or `none` |
| LoggedModel `<run_name>` | The adapter (safetensors), `quollity.lineage.kind=finetuned`, `quollity.lineage.parent=<base model id>` |

Tags `quollity.model_id` and `quollity.base_model_id` on the run point at the two models.

## Config fields

See the comments in `src/quollity/train/configs/example.yaml`. Pin `model.revision` to a
commit SHA for anything you intend to cite; `main` moves.

A local directory (`model.id: runs/models/...`) has no revision. Record where it came from with
`model.hub: {id, commit}` and pin its weights with `model.weights_sha256: {file: sha256}`, using the Hub's
LFS sha256 for that commit. The run refuses a copy that differs. That is not hypothetical: on 2026-11-15
the local Phi-4-mini copy had one corrupt weight shard of the right size (decision 36).
`src/quollity/train/configs/assemble-v1-phi-4-mini.yaml` is the worked example.

`model.load_in_4bit: true` is QLoRA: NF4 base weights via bitsandbytes, with LoRA trained on top. It runs
on CPU. `training.gradient_checkpointing: true` recomputes activations to save memory on long rows.

## Dataset format

One JSON object per line with a `messages` list of `{role, content}` turns (TRL's
conversational format). Track it with DVC first (`data/README.md`); the runner refuses an
untracked path unless the config says `allow_untracked: true`, and then marks the run.

## Tool-use data

`quollity dataset split` writes `train.jsonl` in TRL's conversational format with tool turns: assistant
messages carry `tool_calls`, results are `{"role": "tool", "name": ..., "content": ...}`, and `tools` is the
tool list as a JSON string. TRL 1.17.1 passes all three to the tokenizer's chat template, so **the model's
template decides whether any of it survives** (decision 31). Before the model is loaded the runner renders every
tool-use example and refuses a template that loses the tool definitions, a call's name or arguments, a result or the
answer, and data longer than `training.max_length`. Plain-text data is reported `not_applicable`, not `verified`
(tag `quollity.chat_template.tools`).

- **Template.** I checked two: Qwen2.5's carries tool support, and `HuggingFaceTB/SmolLM2-135M-Instruct`'s
  does not. Check yours; the preflight does. SmolLM2 it drops the tools list and renders a call as an empty turn, silently. For such a model set
  `model.chat_template: path/to/template.jinja`.
- **Length.** The tools list is rendered into every example. With the abr server's nine tools a two-call
  conversation is about 2,800 tokens. Set `training.max_length` above the longest example (the preflight tells
  you); the example config's 1024 would cut off the answer.
- **Loss.** By default the loss covers the whole sequence, tool results included, which teaches a model to write
  tool results. `training.assistant_only_loss: true` limits it to the assistant's calls and answer, for templates TRL can
  mask (TRL ships training templates for several families, listed in `trl/chat_templates/`; I ran only Qwen2.5's). Shown on two examples with a
  random-weight Qwen2.5-style model: the labelled text was the two calls and the answer only.

The wiring proof is `QUOLLITY_RUN_SLOW=1 uv run pytest tests/test_train_tools.py`: a two-example, two-step run on
conversations built by `quollity dataset`, with `trl-internal-testing/tiny-Qwen2ForCausalLM-2.5`. It proves the wiring. It does
not show that a model learns tool use, and its loss means nothing.

## Loading weights

Base weights are loaded with `use_safetensors=True`, so a repository that ships only
pickle checkpoints fails rather than being deserialised. The adapter is saved as
`adapter_model.safetensors`. Keep it that way: `make scan` flags `torch.load` without
`weights_only=True` and any pickle use under `src/`.

## GPU

On a cloud job, `--gpus` installs the CUDA build of torch ([jobs.md](jobs.md)). Add `--device cuda`
to `quollity train` there: it overrides the config's `device` for that run without editing the file, and
is tagged `quollity.train.device_override`. Locally, torch is the CPU build (decision 8). Renting a GPU box
and running the commands by hand: [remote-gpu.md](remote-gpu.md).
