# Brief: a small stable core with plugins and task packs

**Status:** proposal. Nothing here is decided. Each item marked *needs a decision* becomes a
record in `docs/decisions.yaml` only when the owner chooses it.
**Date:** 2026-11-16. **Read against:** decisions 1–32, `docs/architecture-review-2026-11.md`.

## Intent

Keep the meaning of the record fixed while letting the things that produce it change. The
core says what a run, a model, a dataset revision and a result *are*. Training recipes,
evaluation engines, tool environments and scorers are replaceable parts that write into it.
The test of the idea: **a new task pack and a new evaluation adapter can be added without
changing the core.**

This brief does not move the project. It names the line that already runs through
`src/mlops/`, says where that line is crossed today, and lists what it would take to hold it.

## What stays as it is

| Settled | Decision | Why the brief keeps it |
| :--- | :--- | :--- |
| MLflow runs are the experimental record | 5 | The brief adds a portable export of the record, not a second record |
| DVC is dataset provenance; content hash logged as a run input | 5 | Already the identity the core needs for datasets |
| `packages/` holds vendored upstream only; integration code lives in `src/mlops/` | 1, 4 | The core and the plugins are both ours; neither goes in `packages/` |
| Inspect AI is the initial evaluation framework | 6 | It becomes the first evaluation adapter, not a core dependency |
| Multiple evaluation frameworks are deferred until Inspect cannot meet a requirement | 9 | The brief does not reopen this; see Open questions |
| Lineage tags `mlops.lineage.kind` / `mlops.lineage.parent` | 5 | Already a narrow, extensible lineage graph |
| One user, loopback surface, no approval workflow | 9, 15 | Access and policy stay out of scope until decision 9's trigger fires |
| MLOps consumes other projects only through contracted Parquet | 23 | Data adapters follow the same rule |

## The core, mapped to what exists

| Core concept | Already in place | Gap |
| :--- | :--- | :--- |
| **Identity** | MLflow run ids, LoggedModel ids, DVC hashes, MCP registry revisions, upstream SHAs (`mlops.UPSTREAM`) | No named identity for a *task pack* or *adapter* version |
| **Run specification** | Training YAML config; `eval` CLI arguments; `provenance.capture` | Evaluation has no versioned spec file, only flags |
| **Run lifecycle** | MLflow run status (`RUNNING`, `FINISHED`, `FAILED`, `KILLED`) | No `validated` step recorded before execution; failure taxonomy exists only for eval samples |
| **Evidence model** | `EvalResult` v1 (decision 7), per-sample results, traces, reports (decision 18), annotations (decision 17) | v1 is MCP-shaped (below) |
| **Lineage graph** | Lineage tags; dataset hash on runs | Dataset derivations (decision 30/31 views) are not edges in the same graph |
| **Adapter contract** | None written down; each command calls its tool directly | The main piece of new work |
| **Compatibility rules** | `schema_version` on the contract; "new version, never edit" (decision 7) | No stated policy for adapters or task packs |

### Where the core is MCP-shaped today

`src/mlops/eval/contract.py` puts tool use in the core contract:

- `Dimension` is a closed list of the ten tool-use dimensions from the review.
- `FailureClass` is tool-use failures (`wrong_tool`, `bad_arguments`, `misread_result`, …).
- `EvalResult.tools` is a required list of tool environments.

A non-tool task such as extraction or classification has no honest way to fill these. Under
decision 7's rule that means a `schema_version = 2`, not an edit to v1. *Needs a decision.*
One shape that would fit: a small core result (model, dataset, framework, scorers, samples,
aggregates, execution) with named, versioned **facets** for what a task pack adds; MCP's
tools, dimensions and failure classes become the `mcp-tool-use` facet. v1 records stay
readable as they are.

## Adapters (plugins)

A thin declaration each adapter carries, recorded on every run it touches:

```text
capability: train | evaluate | transform | serve | measure | report
interface_version: 1
core_compat: ">=1,<2"
config_schema: JSON Schema
inputs / outputs: what it reads from and writes to the record
source: repo, commit, licence (forks: parent and fork point, per PROVENANCE.md)
```

The core passes a read-only run context (ids, resolved inputs, output locations, limits) and
receives results in the contract shape. It never reaches into adapter internals.

The existing modules already sit roughly on this line:

| Capability | Today | As an adapter |
| :--- | :--- | :--- |
| train | `mlops.train` (TRL/PEFT) | PyTorch/TRL adapter |
| evaluate | `mlops.eval.run` + `tasks/mcp_tooluse.py` | Inspect AI adapter |
| transform | `mlops.dataset`, `mlops.ingest` | Data adapters |
| serve / measure | `mlops.quant`, `mlops.perf` | llama.cpp, GenAI-Perf + RAPL adapters |
| report | `mlops.eval.report`, `mlops.surface` | Report adapters |

Whether this needs a registry and entry points, or only a declared module convention inside
`src/mlops/`, is open. *Needs a decision.* The second is smaller and needs no dependency.

## Task packs

A task pack is versioned on its own and holds: dataset references (DVC), templates, cases,
scorers, acceptance thresholds, an optional training recipe and its evidence facet. A major
version means results are not comparable with earlier ones.

- `mcp-tool-use/v1`: what exists now, case sets under `data/evalsets/`, the MCP task, the
  current scorers and the dimensions and failure classes from contract v1.
- A second, non-tool pack (extraction or classification) is the one that tests the idea.
  Which task, and on which data, is the owner's choice. *Needs a decision.*

## Portable evidence

An export of the record, checksummed and importable, so the evidence does not depend on
MLflow's storage format:

```text
bundle/
  manifest.json        # ids, schema versions, adapter and task-pack versions
  result.json          # EvalResult as recorded
  lineage.json
  samples.jsonl  traces/  artifacts/
  checksums.json
```

The MLflow run stays the record (decision 5); the bundle is derived from it, as reports are
(decision 18). Signing is left out until someone other than the owner needs to verify one.

## Kept out of the core

Training algorithms and hyperparameters; scoring and judge behaviour; MCP protocol detail;
quantisation formats and calibration; hardware metrics; a general "agent" abstraction; UI
components. Each belongs to an adapter or a task pack.

## A first step that proves it

1. Write the adapter declaration and the task-pack layout as a short spec in `docs/`.
2. Express the current Inspect evaluation and `mcp-tool-use` as the first adapter and pack,
   with no behaviour change; the existing record must come out identical.
3. Propose contract v2 (core plus facets) as a decision.
4. Add the second task pack against v2.

If step 4 needs no change to the core, the line holds.

## Open questions

1. **Contract v2.** Core-plus-facets, or another shape? (affects decision 7)
2. **The key test needs a second evaluation adapter.** Decision 9 defers a second framework
   until Inspect falls short. Options: prove the test with the second task pack only; prove
   it with a deliberately trivial in-house adapter; or record that decision 9's trigger has
   been met. Each is a different decision.
3. **Registry or convention** for adapters.
4. **Which non-tool task** for the second pack, and its data source.
5. **Does an evaluation spec file replace the `eval` flags**, or sit beside them?
6. **Dataset derivations as lineage edges**: same tag convention, or a separate lineage file?
