# Quollity

Quollity is a model engineering workbench built on [DVC](https://github.com/iterative/dvc) and
[MLflow](https://github.com/mlflow/mlflow). It covers fine-tuning small language models,
evaluating them on tool use through MCP servers, quantising and serving them, and keeping the
evidence for each step: which data, which code, which result, and who reviewed it.

DVC and MLflow ship inside this repository as source under `packages/`, pinned to exact
upstream commits. One `uv sync` installs both, alongside the `quollity` command.

**Status: early (0.1.0).** It is developed by [DeepCivic](https://github.com/DeepCivic) for its
own work, which centres on Australian entity and sanctions data. The workflow is general, but
the example datasets, prompts and design notes in `docs/` are written for that work. Expect
change, and read [`docs/decisions.yaml`](docs/decisions.yaml) for why things are the way they
are.

## Install

You need Python 3.11 or newer and [uv](https://docs.astral.sh/uv/).

```sh
git clone https://github.com/DeepCivic/Quollity
cd Quollity
uv sync                                     # quollity + dvc + mlflow, editable, from packages/
uv run quollity --versions
```

The repository is about 250 MB because it carries both upstream projects' source.

Optional extras add the heavier parts:

| Extra | Adds | For |
| :--- | :--- | :--- |
| `train` | torch, transformers, trl, peft, bitsandbytes | `quollity train`, `merge` |
| `eval` | Inspect AI, MCP, provider SDKs | `quollity eval`, `generate`, `dataset requests` |
| `notebook` | JupyterLab, JupyterHub | the notebook image |
| `s3`, `gs`, `azure`, `all` | DVC remotes, MLflow extras | cloud storage |

```sh
uv sync --extra train --extra eval
```

Some commands need more than Python:

- **podman** to start the MCP tool servers during evaluation, and to run notebooks and the team server.
- **Node.js** to build the web pages (`cd web && npm ci && npm run build`).
- **A GPU** for training at any useful speed. See [`docs/remote-gpu.md`](docs/remote-gpu.md) for running on a rented one.

## What it does

`dvc` and `mlflow` work exactly as upstream. `quollity` adds the workflow around them:

```sh
uv run quollity tools fetch && uv run quollity tools register   # pinned MCP servers -> MLflow registry
uv run quollity train --config <yaml>                            # LoRA / QLoRA fine-tune, fully recorded
uv run quollity eval --dataset data/evalsets/<name> --model hf/<id>
uv run quollity compare <run a> <run b>                          # paired comparison of two evaluations
uv run quollity adjudicate check|status|accept|reject|finalise data/evalsets/<name>
uv run quollity merge --model-id <adapter> --out runs/merged/<name>
uv run quollity quantise --model-path runs/merged/<name> --method Q8_0 --out runs/quant/<name>-q8
uv run quollity serve --model-id <quantised id>                  # llama-server, OpenAI-compatible
uv run quollity perf --port 8080                                 # GenAI-Perf, with energy and memory
uv run quollity report <eval run> --baseline <eval run>          # an evaluation's evidence as Markdown
uv run quollity bundle export <eval run> --out bundles/<name>    # the same evidence as checksummed files
uv run quollity surface                                          # web pages at http://127.0.0.1:8600
uv run quollity notebook                                         # JupyterLab in the project's image
```

`uv run quollity --help` lists every command. [`docs/first-experiment.md`](docs/first-experiment.md)
walks through a complete experiment from start to finish.

## Documentation

| Doc | Covers |
| :--- | :--- |
| [`docs/first-experiment.md`](docs/first-experiment.md) | one complete experiment, start to finish |
| [`docs/training.md`](docs/training.md) | training config, what a run records, GPU |
| [`docs/evaluation.md`](docs/evaluation.md) | case format, scorers, refusals, where results live |
| [`docs/tool-environments.md`](docs/tool-environments.md) | the pinned MCP servers and their quirks |
| [`docs/lineage.md`](docs/lineage.md) | model lineage tags, merge, compare |
| [`docs/adjudication.md`](docs/adjudication.md) | human verdicts on a case set, annotation after an evaluation |
| [`docs/quantisation.md`](docs/quantisation.md) | GGUF quantisation, the llama.cpp pin, serving |
| [`docs/performance.md`](docs/performance.md) | GenAI-Perf, energy instruments, what each number means |
| [`docs/bundle.md`](docs/bundle.md) | exporting and verifying an evidence bundle |
| [`docs/surface.md`](docs/surface.md) | the web pages: what they show, what they write, how to test them |
| [`docs/connections.md`](docs/connections.md) | named storage connections for DVC, MLflow and ingest |
| [`docs/team.md`](docs/team.md) | a shared MLflow server behind Keycloak sign-in |
| [`docs/jobs.md`](docs/jobs.md) | running train, eval, quantise or perf as a job, locally or in the cloud |
| [`docs/notebooks.md`](docs/notebooks.md) | JupyterLab on one machine, or JupyterHub for a team |
| [`docs/boundary.md`](docs/boundary.md) | how `src/quollity/` is laid out, and the import rule |
| [`docs/schemas/`](docs/schemas/) | the evaluation result contract (v1, v2) |

## The bundled MLflow web UI

MLflow's own UI is a JavaScript app in `packages/mlflow/mlflow/server/js`, and it isn't built in
the source tree. To build it:

```sh
cd packages/mlflow/mlflow/server/js && yarn install && yarn build
```

## Development

```sh
uv run --group dev pytest       # quollity's own tests, in tests/
make smoke provenance check     # more checks are in the Makefile; AGENTS.md says what each proves
```

Changes to the vendored code under `packages/` are recorded in [`PROVENANCE.md`](PROVENANCE.md),
with the upstream commit each project was taken from. [`AGENTS.md`](AGENTS.md) holds the working
rules for this repository, for people and coding agents alike.

## Licence

Apache-2.0. See [`LICENSE`](LICENSE) and [`NOTICE`](NOTICE). DVC and MLflow keep their own
licence files in `packages/dvc/` and `packages/mlflow/`.
