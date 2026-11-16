# Brief: a small stable core with adapters and task packs

**Status:** proposal. Nothing here is decided. Each item marked *needs a decision* becomes a
record in `docs/decisions.yaml` only when the owner chooses it.
**Date:** 2026-11-16 (revised the same day). **Read against:** decisions 1–32,
`docs/architecture-review-2026-11.md`.

## Intent

MCP tool use is the first thing this project trains and evaluates for. It is not the only
thing. The core should say what a run, a model, a dataset revision and a result *are*, with
no assumption about tool use. MCP tool use becomes the first **task pack**, beside others
that follow. Training recipes, evaluation engines and tool environments become **adapters**.

Adapters and task packs stay in this repository, under `src/mlops/`. "Plugin" describes a
boundary in the code, not a separate distribution. If a pack or adapter is later deployed or
published, its packaging is decided then. Nothing here requires a registry, entry points or
a second repository.

The test of the idea: **a second task pack can be added without changing the core.**

## What stays as it is

| Settled | Decision | Why the brief keeps it |
| :--- | :--- | :--- |
| MLflow runs are the experimental record | 5 | The brief adds a portable export of the record, not a second record |
| DVC is dataset provenance; content hash logged as a run input | 5 | Already the identity the core needs for datasets |
| `packages/` holds vendored upstream only; integration code lives in `src/mlops/` | 1, 4 | Core, adapters and packs are all ours and all in `src/mlops/` |
| Inspect AI is the initial evaluation framework | 6 | It becomes the first evaluation adapter, not a core dependency |
| Multiple evaluation frameworks are deferred until Inspect cannot meet a requirement | 9 | Not reopened; the test above needs a second pack, not a second framework |
| Lineage tags `mlops.lineage.kind` / `mlops.lineage.parent` | 5 | Already a narrow, extensible lineage graph |
| One user, loopback surface, no approval workflow | 9, 15 | Access and policy stay out of scope until decision 9's trigger fires |
| MLOps consumes other projects only through contracted Parquet | 23 | Data adapters follow the same rule |

## The core, mapped to what exists

| Core concept | Already in place | Gap |
| :--- | :--- | :--- |
| **Identity** | MLflow run ids, LoggedModel ids, DVC hashes, upstream SHAs (`mlops.UPSTREAM`) | No recorded identity for a task pack or adapter version |
| **Run specification** | Training YAML config; `eval` CLI arguments; `provenance.capture` | Evaluation has no versioned spec file, only flags |
| **Run lifecycle** | MLflow run status (`RUNNING`, `FINISHED`, `FAILED`, `KILLED`) | No `validated` step recorded before execution |
| **Evidence model** | `EvalResult` v1 (decision 7), per-sample results, traces, reports (18), annotations (17) | v1 is MCP-shaped (below) |
| **Lineage graph** | Lineage tags; dataset hash on runs | Dataset derivations are not edges in the same graph |
| **Adapter and pack boundary** | Implicit: `train` is already tool-neutral; everything under `eval/` assumes MCP | The main piece of work |
| **Compatibility rules** | `schema_version` on the contract; "new version, never edit" (7) | No stated policy for adapters or packs |

### Where MCP is in the core today

| Place | What assumes tool use |
| :--- | :--- |
| `eval/contract.py` | `Dimension` (the ten tool-use dimensions), `FailureClass` (`wrong_tool`, `bad_arguments`, …), required `EvalResult.tools` |
| `eval/cases.py` | `Expected` is tools, allowed and forbidden tools, arguments; `Case.servers` |
| `eval/adjudicate.py` | `check` validates server keys against the MCP tool specs |
| `eval/run.py` | Always runs the `mcp_tooluse` task and looks up the MCP server registry |
| `eval/generate.py` | Drafts cases by listing MCP tools |
| `eval/scorers.py`, `eval/tasks/` | Tool-call scorers and the MCP task |

`train/` is already neutral: `tooltemplate.preflight` returns `not_applicable` when the data
has no tool content. `compare`, `annotate` and `report` read `EvalResult` and are neutral
apart from what the contract carries.

The contract change is the one that needs a decision. Under decision 7's rule a non-tool
result means `schema_version = 2`, not an edit to v1. One possible shape: a small core
result (model, dataset, framework, scorers, samples, aggregates, execution) plus a named,
versioned **facet** for each pack, MCP's tools, dimensions and failure classes becoming the
`mcp-tool-use` facet. v1 records stay readable as they are. *Needs a decision.*

## Proposed layout

Everything stays in `src/mlops/`. Names are placeholders.

```text
src/mlops/
  provenance.py tracking.py data.py ingest/      # core, unchanged
  eval/          # neutral: contract, cases (core fields), compare, annotate, report, adjudicate (core checks)
  train/         # unchanged; already neutral
  adapters/
    inspect/     # run + record: Inspect log -> contract
  packs/
    mcp_tool_use/
      tools.py scorers.py generate.py task.py    # moved from eval/
      cases.py   # the Expected fields that are tool-specific
      dataset/ register/                         # moved; both build MCP data from the pinned servers
  quant/ perf/ surface/                          # unchanged
```

The CLI keeps every command name (`mlops tools`, `mlops eval`, …); only the module each one
imports changes.

## Order of work

Each step is one commit, keeps the existing record identical, and stays inside the diff-size
rule in `AGENTS.md`.

1. **Move without changing behaviour.** Move the MCP modules into `packs/mcp_tool_use/`, the
   Inspect runner and record writer into `adapters/inspect/`, and update imports, the CLI
   table and tests. Contract v1 untouched. Old import paths are not kept.
2. **Neutral seams.** `cases.py` keeps the core fields; the pack supplies its expectations.
   `adjudicate check` runs core checks and calls the pack's checks. `run` takes a pack name,
   defaulting to `mcp-tool-use`.
3. **Contract v2** with facets, after its decision record. v1 stays readable.
4. **A second pack** against v2. If it needs no core change, the boundary holds.

## Portable evidence

An export of the record, checksummed and importable, so the evidence does not depend on
MLflow's storage format:

```text
bundle/
  manifest.json        # ids, schema versions, adapter and pack versions
  result.json          # EvalResult as recorded
  lineage.json
  samples.jsonl  traces/  artifacts/
  checksums.json
```

Derived from the MLflow run, as reports are (decision 18). Not part of steps 1–4.

## Kept out of the core

Training algorithms and hyperparameters; scoring and judge behaviour; MCP protocol detail;
quantisation formats and calibration; hardware metrics; a general "agent" abstraction; UI
components. Each belongs to an adapter or a pack.

## Open questions

1. **Layout and names** above (`adapters/`, `packs/`, what moves where).
2. **Contract v2 shape.** Core plus facets, or another shape? (affects decision 7)
3. **Which non-tool task** is the second pack, and its data source.
4. **Evaluation spec file**: replaces the `eval` flags, or sits beside them?
5. **Dataset derivations as lineage edges**: same tag convention, or a separate file?
