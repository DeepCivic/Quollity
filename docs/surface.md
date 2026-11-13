# The surface

`mlops surface` is the engineering interface the architecture review places at phase 7
(decision 15): a FastAPI BFF over the MLflow record and the case sets, and a React app
that shows them. It stores nothing. Every page is a read of MLflow or of a case set at
the moment you load it, so it cannot disagree with `mlflow ui` for longer than a reload.

```sh
cd web && npm ci && npm run build && cd ..     # once, and after changing web/src
uv run mlops surface                            # http://127.0.0.1:8600
```

Without the build step the API still runs (`/api`, interactive docs at `/api/docs`) and the
command says the pages are missing. `MLFLOW_TRACKING_URI` selects the record as it does for
every other command; `--evalsets-dir` selects the case sets (default `data/evalsets`).

## Pages

| Page | Shows | Reads |
| :--- | :--- | :--- |
| Runs | Every run, newest first, filterable by kind; a run opens to its params, metrics, tags and artefact paths | `/api/runs`, `/api/runs/{id}` |
| Models | LoggedModels indented as the lineage tree (base, fine-tuned, quantised), with each model's latest evaluation rates | `/api/models` |
| Evaluation | Runs that carry the result contract; tick two to compare. A run opens to model and case-set identity, cost per successful task, scorer rates and the samples | `/api/runs?kind=evaluation`, `/api/evaluations/{id}` |
| Compare | `mlops compare` for two runs: per-scorer rates, difference, bootstrap interval, McNemar p | `/api/compare?a=&b=` |
| Quantisation | Each quantised model against its parent: GGUF size, task completion of each, the change, throughput and joules per token | `/api/models` |
| Performance | GenAI-Perf runs: TTFT, inter-token latency, p95 latency, throughput, peak server memory, energy | `/api/runs?kind=performance` |
| Adjudication | Case sets, their checks and verdicts; accept, flag, reject, finalise | `/api/evalsets`, `/api/evalsets/{name}` |

## What the pages write

Two things, both through the functions the CLI uses:

- **Verdicts** on the Adjudication page: `POST /api/evalsets/{name}/verdicts` and
  `/finalise` call `mlops.eval.adjudicate` (docs/adjudication.md). Reviewing ends, as on
  the command line, with `uv run dvc add data/evalsets/<name>` and a commit; the page says
  so when a set is adjudicated but not tracked.
- **Annotations** on an evaluation's samples: `POST /api/evaluations/{id}/annotations`
  calls `mlops.eval.annotate` (decision 17). "Case is wrong" flags the case and reopens
  its set.

Editing a case (`edit` verdicts) is not on the page; use `mlops adjudicate apply`.
Nothing on the surface starts a training, evaluation, quantisation or perf job.

## What it will not tell you

- **Run kind is inferred.** Earlier phases wrote no kind tag, so a run is called an
  evaluation because it carries `mlops.schema_version`, a perf run because it has `perf.*`
  metrics, and so on (`queries.run_kind`). A run from outside these commands shows as `other`.
- **Energy is three-valued.** Measured (with the instrument), not measured, or not
  recorded by that run. A joule figure is never shown for the last two.
- **A rate over nothing is "not applicable"**, not 0%.
- **The quantisation change** compares the latest evaluation of the model and of its
  parent, and only when both used the same case-set hash. Otherwise the page says the
  case sets differ rather than showing a difference.

## No authentication

The server binds `127.0.0.1` and refuses any other `--host` unless `--allow-remote` is
given, because two endpoints write to the case sets and nothing checks who is asking. Use
an SSH tunnel to reach it from another machine.

## Developing the pages

```sh
uv run mlops surface                 # the API on :8600
cd web && npm run dev                # Vite on :5173, /api proxied to :8600
```

To look at the pages without real runs, seed a synthetic record (every number invented,
model names carry "fixture"):

```sh
uv run python -m tests.fixtures.record /tmp/mlops-demo
MLFLOW_TRACKING_URI=sqlite:////tmp/mlops-demo/mlflow.db uv run mlops surface --evalsets-dir /tmp/mlops-demo/evalsets
```

## Tests

| Command | Proves |
| :--- | :--- |
| `uv run pytest tests/test_surface.py tests/test_annotate.py` | Every endpoint over a seeded record: shapes, the two writes, 404/400/409/422, path traversal refused, public bind refused |
| `cd web && npm run e2e` | The built pages in Chromium against the real server over a seeded record: each page, compare, annotate, the adjudicate-finalise-reopen cycle, phone-width overflow |

`npm run e2e` needs `uv sync --extra eval` and a Chromium for the pinned
`@playwright/test` (`npx playwright install chromium`). Both suites use the synthetic
record; neither proves the pages against a real training or evaluation run.

npm dependencies are pinned exactly in `web/package.json` (each the newest release at
least two weeks old on 2026-11-13) and locked in `web/package-lock.json`. Components under
`web/src/components/ui` are shadcn/ui-style source kept in the tree, not a package.
