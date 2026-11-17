# MLOps

A private combined distribution of [DVC](https://github.com/iterative/dvc) and
[MLflow](https://github.com/mlflow/mlflow), vendored as source under `packages/`.

```sh
uv sync                 # installs mlops + dvc + mlflow (editable, from packages/)
uv run dvc --version
uv run mlflow --version
uv run python -c "import mlops; print(mlops.versions())"
```

Both projects keep their own import names and CLIs. See `PROVENANCE.md` for the fork
points and local modifications, and `NOTICE` for licensing.

## MLflow web UI

The MLflow UI is a JS app in `packages/mlflow/mlflow/server/js` and isn't built in
the source tree. To build it:

```sh
cd packages/mlflow/mlflow/server/js && yarn install && yarn build
```

## Engineering layer

`src/mlops/` is the engineering layer the architecture review describes (decisions 4–17):
training, MCP tool-use evaluation and the record they leave in MLflow. The walkthrough for
the first complete experiment is `docs/first-experiment.md`.

```sh
uv sync --extra train --extra eval
uv run mlops tools fetch && uv run mlops tools register   # pinned MCP servers -> MLflow registry
uv run mlops train --config <yaml>                        # LoRA fine-tune, full record
uv run mlops generate --prompt <file> --out data/evalsets/<name> --model <provider/model>
uv run mlops eval --dataset data/evalsets/<name> --model hf/<id>
uv run mlops merge --model-id <adapter> --out runs/merged/<name>
uv run mlops compare <run a> <run b>
uv run mlops adjudicate check|status|accept|reject|finalise data/evalsets/<name>
uv run mlops quantise --model-path runs/merged/<name> --method Q8_0 --out runs/quant/<name>-q8
uv run mlops serve --model-id <quantised id>                 # then, in another shell:
uv run mlops perf --port 8080                                # GenAI-Perf + energy
uv run mlops annotate add <eval run> <sample> --judgement scorer_wrong --reviewer <you>
uv run mlops report <eval run> --baseline <eval run> --attach # evidence as Markdown
uv run mlops bundle export <eval run> --out bundles/<name>   # evidence as checksummed files
uv run mlops surface                                         # the pages, http://127.0.0.1:8600
```

| Doc | Covers |
| :--- | :--- |
| `docs/training.md` | config, what a training run records, GPU |
| `docs/evaluation.md` | case format, scorers, refusals, where the record lives |
| `docs/tool-environments.md` | the pinned MCP servers and their quirks |
| `docs/lineage.md` | model lineage tags, merge, compare |
| `docs/adjudication.md` | verdicts on a case set, quality checks, annotation after an evaluation |
| `docs/quantisation.md` | GGUF quantisation, the llama.cpp pin, serving |
| `docs/performance.md` | GenAI-Perf, energy instruments, what each number is |
| `docs/bundle.md` | exporting a run's evidence as files, verifying a bundle, what it leaves out |
| `docs/surface.md` | the BFF and pages, what they write, how to test them |
| `docs/boundary.md` | core, adapters, packs and surface; which module is which; the import rule |
| `docs/schemas/eval-result-v1.json` | the evaluation result contract |
| `docs/schemas/eval-result-v2.json` | version 2 of it: a pack-neutral core plus facets, written beside v1 |

## Where this is going

`docs/architecture-review-2026-11.md` is the peer review of the intended model engineering,
training and evaluation capability (MLflow as the experimental record, DVC for provenance,
Inspect AI for MCP/tool-use evaluation). The commitments it makes are recorded as decisions
4–9 in `docs/decisions.yaml`; `src/mlops/` is where the engineering layer is built.
