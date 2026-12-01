# The surface

`quollity surface` is the engineering interface the architecture review places at phase 7
(decision 15): a FastAPI BFF over the MLflow record and the case sets, and a React app
that shows them. It stores nothing. Every page is a read of MLflow or of a case set at
the moment you load it, so it cannot disagree with `mlflow ui` for longer than a reload.

```sh
cd web && npm ci && npm run build && cd ..     # once, and after changing web/src
uv run quollity surface                            # http://127.0.0.1:8600
```

Without the build step the API still runs (`/api`, interactive docs at `/api/docs`) and the
command says the pages are missing. `MLFLOW_TRACKING_URI` selects the record as it does for
every other command; `--evalsets-dir` selects the case sets (default `data/evalsets`), `--data-dir`
the datasets' sidecars (default `data/`) and `--notebooks-dir` the notebooks folder (default `notebooks/`).
`--notebooks-url` (default `$QUOLLITY_NOTEBOOKS_URL`) is the team's JupyterHub that the Notebooks page links to;
only an `http://` or `https://` address is accepted.

## Pages

| Page | Shows | Reads |
| :--- | :--- | :--- |
| Runs | Every run, newest first, filterable by kind; a run opens to its params, metrics, tags and artefact paths | `/api/runs`, `/api/runs/{id}` |
| Models | LoggedModels indented as the lineage tree (base, fine-tuned, quantised), with each model's latest evaluation rates | `/api/models` |
| Evaluation | Runs that carry the result contract; tick two to compare. A run opens to model and case-set identity, cost per successful task, scorer rates and the samples | `/api/runs?kind=evaluation`, `/api/evaluations/{id}` |
| Compare | `quollity compare` for two runs: per-scorer rates, difference, bootstrap interval, McNemar p | `/api/compare?a=&b=` |
| Quantisation | Each quantised model against its parent: GGUF size, task completion of each, the change, throughput and joules per token | `/api/models` |
| Performance | GenAI-Perf runs: TTFT, inter-token latency, p95 latency, throughput, peak server memory, energy | `/api/runs?kind=performance` |
| Adjudication | Case sets, their checks and verdicts; accept, flag, reject, finalise | `/api/evalsets`, `/api/evalsets/{name}` |
| Datasets | Each `.dvc` sidecar under `data/`: hash, size, whether its files are in this checkout (present, not whether they match), and the runs that recorded its hash; DVC's default remote; the ingest contracts. The same listing as `quollity data list` (decision 63) | `/api/datasets` |
| Notebooks | The team's JupyterHub as a link (when `--notebooks-url` is given), the command for one on this machine, whether this checkout's notebook image is built, and each `.ipynb` under `notebooks/` on this machine's disk, linked into the signed-in person's own hub server. A member's own folder is their podman volume and is not listed. Starts nothing (decision 66) | `/api/notebooks` |
| Connections | Each store in `connections.yaml`: kind, location, which credential variables are set (never their values), and a reachability test on request | `/api/connections`, `/api/connections/{name}/test` |

## What the pages write

Two things, both through the functions the CLI uses:

- **Verdicts** on the Adjudication page: `POST /api/evalsets/{name}/verdicts` and
  `/finalise` call `quollity.eval.adjudicate` (docs/adjudication.md). Reviewing ends, as on
  the command line, with `uv run dvc add data/evalsets/<name>` and a commit; the page says
  so when a set is adjudicated but not tracked.
- **Annotations** on an evaluation's samples: `POST /api/evaluations/{id}/annotations`
  calls `quollity.eval.annotate` (decision 17). "Case is wrong" flags the case and reopens
  its set.

Editing a case (`edit` verdicts) is not on the page; use `quollity adjudicate apply`.
Nothing on the surface starts a training, evaluation, quantisation or perf job.

## What it will not tell you

- **Run kind is inferred.** Earlier phases wrote no kind tag, so a run is called an
  evaluation because it carries `quollity.schema_version`, a perf run because it has `perf.*`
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
uv run quollity surface                 # the API on :8600
cd web && npm run dev                # Vite on :5173, /api proxied to :8600
```

To look at the pages without real runs, seed a synthetic record (every number invented,
model names carry "fixture"):

```sh
uv run python -m tests.fixtures.record /tmp/quollity-demo
MLFLOW_TRACKING_URI=sqlite:////tmp/quollity-demo/mlflow.db uv run quollity surface --evalsets-dir /tmp/quollity-demo/evalsets
```

## Tests

| Command | Proves |
| :--- | :--- |
| `uv run pytest tests/test_notebook.py` | The Notebooks listing: links into the hub, checkpoints skipped, image built / not built / unknown, a hub address that is not http(s) refused, and `/api/notebooks` giving the same thing |
| `uv run pytest tests/test_datasets.py` | The dataset listing: sidecars, unreadable ones listed, contracts, runs joined on hash, the CLI and `/api/datasets` giving the same thing |
| `uv run pytest tests/test_surface.py tests/test_annotate.py` | Every endpoint over a seeded record: shapes, the two writes, 404/400/409/422, path traversal refused, public bind refused |
| `cd web && npm run e2e` | The built pages in Chromium against the real server over a seeded record: each page, compare, annotate, the adjudicate-finalise-reopen cycle, phone-width overflow, and the keyboard check below |

`npm run e2e` needs `uv sync --extra eval` and a Chromium for the pinned
`@playwright/test` (`npx playwright install chromium`). Both suites use the synthetic
record; neither proves the pages against a real training or evaluation run.

npm dependencies are pinned exactly in `web/package.json` (each the newest release at
least two weeks old on 2026-11-13) and locked in `web/package-lock.json`. Components under
`web/src/components/ui` are shadcn/ui-style source kept in the tree, not a package.

A control with behaviour of its own (keyboard handling, focus management, ARIA wiring) is a
Radix Primitive (MIT) wrapped in a file under `web/src/components/ui`, not written by hand
(decision 45). Today those are the kind tabs on Runs and the reason dialog on Adjudication.
A control the browser already provides (button, link, checkbox, text input, table) stays native.

## Accessibility

The target is WCAG 2.2 level AA (decision 44). One thing is checked on every `npm run e2e`,
in `web/e2e/a11y.spec.ts`: a keyboard pass over the shell. The first Tab stop is "Skip to
content", a page change moves focus to the new content, and each page sets its own title.

Nothing checks colour contrast or ARIA structure automatically. The usual tool, axe-core, is
MPL-2.0, and the owner keeps only permissively licensed tools (2026-11-16). It was run once
while the target was set: it found the light-scheme status badges under 4.5:1, which were
darkened until it passed, and was then removed. A later colour change is not re-measured.

Nobody has used these pages with a screen reader, and reading order, wording and the
keyboard path through each page's own controls have not been reviewed by a person.

## Plan: what the surface does not do yet (proposed 2026-11-15, not accepted)

The owner's verdict on 2026-11-15 is that the surface is not doing enough. This section says
where, grounded in the code as it stands, and orders the fixes by what the first milestone
(decision 33: one model for abr-au and sanctions-au) needs. Nothing below is built. I have not
started the app or run its end-to-end tests since this section was written, so "works today"
is not claimed for any page above.

The architecture review warned against a comprehensive dashboard before the workflows are
used (its "avoid initially" list). The test for each item is therefore the same: does it
remove a step the owner currently does by reading JSON or running a command to see something?

### Gaps, with their cause

| # | Gap | Cause today |
| :--- | :--- | :--- |
| 1 | A failed sample cannot be read: no tool calls, arguments, results or final answer | The result contract carries `tool_calls` as a count and a `trace_ref` only (`docs/schemas/eval-result-v1.json`), so there is nothing to show without opening the Inspect log |
| 2 | No view of an assembled entity: the model's record against the gold record, field by field, with unsourced fields marked | The assemble case type and its scorers do not exist yet (decision 33) |
| 3 | No page answers the M1 question: which model and quantisation is the smallest one above the thresholds | Quantisation compares a model to its parent only; the thresholds are not set; no page ranks variants on accuracy, calls, seconds and joules together |
| 4 | A case cannot be edited, and the 20 assemble cases cannot be read with their `metadata.record` and check note | Only accept, flag, reject and finalise are on the page; `edit` is `quollity adjudicate apply` |
| 5 | The data side is invisible: which frames the live `verify` confirmed or held back, per server, the split, the audit, the snapshot age of the screening data | These live in files under the register, `data/` and `calls.jsonl`; no endpoint reads them |
| 6 | Nothing says which tool servers are pinned, at what schema digest, and whether the image and snapshots are present | `quollity tools discover` prints it; the surface does not |
| 7 | No job can be started or watched: train, quantise, evaluate, benchmark | Deliberate in decision 15 ("stores nothing"), not an oversight |

### Order

1. **Sample transcript (gap 1).** Needs the first choice below. A sample opens to: the input,
   the expected block, each tool call with its arguments and result, the final answer, the
   scores, the failure class. Everything else on the Evaluation page already points at samples.
2. **Case page that can edit and show `metadata` (gap 4).** Reuse `quollity.eval.adjudicate`;
   add the `edit` verdict, and show `metadata.record` and `metadata.check` beside each case.
   This is what the owner needs to review `assemble-v1`.
3. **Assemble view (gap 2)**, once the field-level scorer exists: gold field, model field, and
   one of matched, wrong, missing or unsourced, so "no field without a tool-result source" is
   visible, not a number.
4. **Variants page for M1 (gap 3):** one row per model and quantisation, with field accuracy,
   calls per entity, seconds per entity and joules per token, each against the threshold in the
   eval config. A threshold that is not set shows "not set", and no variant is marked as the
   answer.
5. **Data and tools pages (gaps 5 and 6)**, read-only: counts from `verify` by server and
   outcome, split and audit results, tool pins and digests, snapshot version and age.
6. **Jobs (gap 7)** last, and only if the owner wants it (second choice below).

Each page ships with a fixture-based Playwright test, as the existing seven do. A page that
reads a file the producing command has not yet written says so and shows no number.

### Choices the owner has to make

- **Where a transcript comes from.** (a) Read the Inspect log named by `trace_ref`. This keeps
  the contract at v1, but I have not checked that the log is kept, where, or that its format is
  stable enough to read. (b) Add the call sequence to the contract as `result-v2`, so a run is
  self-contained; v1 runs keep showing as v1, and old runs are not rewritten. I would check (a)
  first, since (b) is a schema change.
- **Whether the surface starts jobs.** (a) No: each page shows the exact command to copy,
  filled in. Decision 15 stands. (b) Yes: the server launches the command, keeps its log and
  status in MLflow tags, and a job table appears. This changes decision 15 and adds a long-running
  process to a server that today is a pure read. Recommended for M1: (a).
- **Whether the surface may read outside MLflow and the case sets.** Gaps 5 and 6 need
  the register snapshots, `calls.jsonl` and the tool specs. Decision 15 says a page "can never hold
  a fact MLflow does not"; those pages would hold facts from files. Either log them to MLflow
  when produced, or amend decision 15 to name these paths.

A decision record (34) is written when the owner chooses, not before.
