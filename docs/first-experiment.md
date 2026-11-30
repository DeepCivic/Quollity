# The first experiment

The architecture review's first milestone: one base model, one controlled fine-tune, one
DVC-versioned dataset, one MCP evaluation suite, a recorded baseline. Every step below is
one command; what each one records is in `docs/training.md`, `docs/evaluation.md`,
`docs/tool-environments.md` and `docs/lineage.md`.

## 0. Environment

```sh
uv sync --extra train --extra eval          # CPU torch; see docs/training.md for GPU
uv run quollity --versions
```

`MLFLOW_TRACKING_URI` defaults to `sqlite:///mlflow.db` at the repo root. Open the UI with
`uv run mlflow ui --backend-store-uri sqlite:///mlflow.db`.

## 1. Tool environments

```sh
uv run quollity tools fetch        # pins verified, one podman image built per server (needs host podman)
uv run quollity tools discover     # see what each server advertises
uv run quollity tools register     # tool schemas into MLflow's MCP registry, with a digest
```

## 2. Training data

Put the SFT set at `data/sft/<name>/train.jsonl` (one `{"messages": [...]}` per line), then:

```sh
uv run dvc add data/sft/<name> && git commit -m "Add SFT set <name>" && uv run dvc push
```

## 3. Baseline evaluation set

Write your generation prompt to a file, then:

```sh
uv run quollity generate --prompt prompts/<name>.txt --servers gleif,ausecon \
    --model <provider/model> --n 30 --out data/evalsets/<name>
```

Read every case in `data/evalsets/<name>/cases.jsonl`; fix or delete; set
`adjudicated: true` in `meta.yaml`. Then `uv run dvc add data/evalsets/<name>` and commit.
Hand-written cases in the same format are fine too (`docs/evaluation.md`).

## 4. Baseline

```sh
uv run quollity eval --dataset data/evalsets/<name> --servers gleif,ausecon --model hf/<base id> \
    --experiment <experiment>
```

Note the printed `run_id`: that is the baseline.

## 5. Fine-tune

```sh
cp src/quollity/train/configs/example.yaml configs/<name>.yaml   # edit model, dataset, lora, steps
uv run quollity train --config configs/<name>.yaml
```

Note the printed `model_id` (the adapter) and `base_model_id`.

## 6. Evaluate the fine-tune

```sh
uv run quollity merge --model-id <model_id> --out runs/merged/<name>
uv run quollity eval --dataset data/evalsets/<name> --servers gleif,ausecon \
    --model hf/local -M model_path=runs/merged/<name> --mlflow-model-id <model_id> \
    --experiment <experiment>
```

## 7. Compare

```sh
uv run quollity compare <baseline run_id> <fine-tune run_id> --attach
```

## What you now have

In MLflow: a base LoggedModel, an adapter LoggedModel with lineage to it, a training run
naming the dataset revision and execution conditions, two evaluation runs each carrying
`evaluation/result-v1.json`, per-sample tables, traces, and a comparison with confidence
intervals attached to the second. In git: the `.dvc` pins for both datasets and the
config. That is the review's "complete experiment"; everything after it (quantisation,
energy, Argilla, a surface) is a later phase with its own decision record.
