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

Adapters and task packs stay in this repository, under `src/quollity/`. "Plugin" describes a
boundary in the code, not a separate distribution. If a pack or adapter is later deployed or
published, its packaging is decided then. Nothing here requires a registry, entry points or
a second repository.

The test of the idea: **a second task pack can be added without changing the core.**

## What stays as it is

| Settled | Decision | Why the brief keeps it |
| :--- | :--- | :--- |
| MLflow runs are the experimental record | 5 | The brief adds a portable export of the record, not a second record |
| DVC is dataset provenance; content hash logged as a run input | 5 | Already the identity the core needs for datasets |
| `packages/` holds vendored upstream only; integration code lives in `src/quollity/` | 1, 4 | Core, adapters and packs are all ours and all in `src/quollity/` |
| Inspect AI is the initial evaluation framework | 6 | It becomes the first evaluation adapter, not a core dependency |
| Multiple evaluation frameworks are deferred until Inspect cannot meet a requirement | 9 | Not reopened; the test above needs a second pack, not a second framework |
| Lineage tags `quollity.lineage.kind` / `quollity.lineage.parent` | 5 | Already a narrow, extensible lineage graph |
| One user, loopback surface, no approval workflow | 9, 15 | Access and policy stay out of scope until decision 9's trigger fires |
| Quollity consumes other projects only through contracted Parquet | 23 | Data adapters follow the same rule |

## The core, mapped to what exists

| Core concept | Already in place | Gap |
| :--- | :--- | :--- |
| **Identity** | MLflow run ids, LoggedModel ids, DVC hashes, upstream SHAs (`quollity.UPSTREAM`) | No recorded identity for a task pack or adapter version |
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

## How modules sort today

| Role | Modules |
| :--- | :--- |
| Core | `provenance`, `tracking`, `data`, `ingest/`; in `eval/`: `contract` (core part), `cases` (core fields), `compare`, `annotate`, `report`, `adjudicate` (structural checks) |
| Adapter: train | `train/` (TRL/PEFT), already tool-neutral |
| Adapter: evaluate | `eval/run`, `eval/record` (Inspect log to contract) |
| Adapter: serve / measure | `quant/`, `perf/` |
| Pack: `mcp-tool-use` | `eval/tools`, `eval/scorers`, `eval/generate`, `eval/tasks/mcp_tooluse`; MCP parts of `contract`, `cases`, `adjudicate`; `dataset/`, `register/` |
| Surface | `surface/` |

## Treatments

These are alternatives and complements, ordered from least to most disruptive. None deletes
or rewrites existing code until treatment 6. Each can stop where it is; later ones do not
depend on earlier ones unless stated.

| # | Treatment | What it changes | Buys | Costs | Undo |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | **Boundary map only** | Adds a doc (the table above, kept current) | A shared picture; no code risk | Nothing enforces it; drifts unless maintained | Delete the doc |
| 2 | **Import-direction test** | Adds one test: core modules may not import pack modules. Today's crossings (`contract`, `cases`, `adjudicate`, `run`) are listed as named exceptions | Stops new coupling; the exception list is a to-do list | One more test; exceptions must be removed by hand as seams land | Delete the test |
| 3 | **Additive façades** | Adds `packs/mcp_tool_use/` and `adapters/inspect/` as packages that re-export the existing modules; nothing moves | New code can import by role now; files stay put | Two import paths for the same code until something moves | Delete the two packages |
| 4 | **Seams in place** | `run` gains a `--pack` option defaulting to `mcp-tool-use`; `adjudicate check` calls the pack's checks; `cases` accepts pack-supplied expectations. Files stay where they are | The second pack has somewhere to plug in; MCP behaviour unchanged | Touches existing modules; needs the existing tests to pass unchanged as proof | Revert the commit |
| 5 | **Contract v2 beside v1** | A new schema (core plus per-pack facets) written *in addition to* v1, under its own artefact path. v1 writer untouched | Non-tool results become recordable; every existing reader keeps working | Two artefacts per run until v1 is retired; needs its decision record (decision 7 rule) | Stop writing v2 |
| 6 | **Physical move with shims** | Moves modules into `packs/` and `adapters/`; the old paths stay as thin re-exports | The tree shows the boundary | Largest diff (~30 files with tests); shims to retire later | Revert the move; shims mean no caller broke |
| 7 | **Physical move, no shims** | As 6, old paths removed | Single import path | Breaks any caller outside this repo's tests; not non-destructive | Revert the commit |
| 8 | **Second pack as new code only** | Adds `packs/<task>/` beside the existing code; nothing existing moves | Tests the boundary directly: whatever it cannot do without touching the core is the real coupling list | Needs 4 and 5 to record a result honestly; otherwise it stops at the v1 contract | Delete the directory |

Combinations that hold together: 1 alone; 1 + 2; 2 + 3 + 4; 4 + 5 + 8 (tests the idea
without moving anything); 6 or 7 at any later point.

In every treatment the CLI keeps every command name (`quollity tools`, `quollity eval`, …) and the
existing MLflow record stays identical for MCP runs.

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

Derived from the MLflow run, as reports are (decision 18). Independent of the treatments.

## Kept out of the core

Training algorithms and hyperparameters; scoring and judge behaviour; MCP protocol detail;
quantisation formats and calibration; hardware metrics; a general "agent" abstraction; UI
components. Each belongs to an adapter or a pack.

## Open questions

1. **Which treatments**, and the names `adapters/` and `packs/` if 3, 6 or 7 are used.
2. **Contract v2 shape.** Core plus facets, or another shape? (affects decision 7)
3. **Which non-tool task** is the second pack, and its data source.
4. **Evaluation spec file**: replaces the `eval` flags, or sits beside them?
5. **Dataset derivations as lineage edges**: same tag convention, or a separate file?
