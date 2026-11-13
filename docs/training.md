# Training

`mlops train` runs a LoRA supervised fine-tune from a YAML config and leaves a record in
MLflow that answers "what exactly entered this experiment" (decision 5).

## Run

```sh
uv sync --extra train                 # once
cp src/mlops/train/configs/example.yaml my-run.yaml   # edit it
uv run mlops train --config my-run.yaml
uv run mlflow ui --backend-store-uri sqlite:///mlflow.db
```

The record goes to `MLFLOW_TRACKING_URI` if set, otherwise `sqlite:///<repo>/mlflow.db`.
The file-based `./mlruns` store is refused by this MLflow build; use SQLite or a server.

## What the run records

| Where | What |
| :--- | :--- |
| Tags `mlops.env.*` | Git commit and dirtiness, `uv.lock` sha256, Python, CPU, GPUs, versions of every tracked package, the three vendored upstream SHAs |
| Artefact `provenance/execution_conditions.json` | The same, unflattened, plus OS and memory |
| Run input + tags `mlops.dataset.*` | The DVC hash from the dataset's `.dvc` sidecar. With `allow_untracked: true` (fixtures only) a sha256 and `mlops.dataset.tracking=none` instead |
| Params `cfg.*` + artefact `config/train.yaml` | The resolved config, every field |
| Metrics `train_loss`, `learning_rate`, ... | From the Trainer's MLflow reporter |
| Metrics `resource.*` + tags `mlops.energy_*` | Wall-clock, CPU seconds, peak RSS; RAPL joules when `/sys/class/powercap` is readable, else `energy_measured=false` |
| LoggedModel `base:<name>` | External model, `mlops.lineage.kind=base`, HF id and revision |
| LoggedModel `<run_name>` | The adapter (safetensors), `mlops.lineage.kind=finetuned`, `mlops.lineage.parent=<base model id>` |

Tags `mlops.model_id` and `mlops.base_model_id` on the run point at the two models.

## Config fields

See the comments in `src/mlops/train/configs/example.yaml`. Pin `model.revision` to a
commit SHA for anything you intend to cite; `main` moves.

## Dataset format

One JSON object per line with a `messages` list of `{role, content}` turns (TRL's
conversational format). Track it with DVC first (`data/README.md`); the runner refuses an
untracked path unless the config says `allow_untracked: true`, and then marks the run.

## Loading weights

Base weights are loaded with `use_safetensors=True`, so a repository that ships only
pickle checkpoints fails rather than being deserialised. The adapter is saved as
`adapter_model.safetensors`. Keep it that way: `make scan` flags `torch.load` without
`weights_only=True` and any pickle use under `src/`.

## GPU

`device: cuda` in the config plus CUDA wheels: change the `pytorch-cpu` index in
`pyproject.toml` to the matching CUDA index and re-run `uv lock && uv sync --extra train`.
Nothing in `src/` changes.
