# The boundary: core, adapters, packs, surface

MCP tool use is the first thing this project trains and evaluates for, not the only thing.
The code under `src/mlops/` is sorted into four roles so that a second kind of task can be
added without changing what a run, a model, a dataset revision or a result *is*
(decision 38; the background is `docs/plugin-core-brief.md`).

| Role | What it holds | May import |
| :--- | :--- | :--- |
| **Core** | Identity, provenance, the result contract, case sets, comparison, annotation, reports | Core |
| **Adapter** | One outside engine each: a training recipe, an evaluation framework, a runtime, a measuring tool | Core, adapters |
| **Pack** | One kind of task: its cases' expectations, scorers, tool environments, dataset builders | Core, adapters, packs |
| **Surface** | The pages and the API behind them | Anything |

"Plugin" names a boundary in the code. Everything stays in this repository and this
distribution; there is no registry, no entry point and no second repository.

## Where each module sits

The assignment is data, in [`src/mlops/boundary.py`](../src/mlops/boundary.py) (`ROLES`).
That file is the source; this table is a reading of it, and
`tests/test_boundary.py` fails if a module under `src/mlops/` has no role.

| Role | Modules |
| :--- | :--- |
| Core | `provenance`, `tracking`, `data`, `cli`, `roles`, `ingest/`; in `eval/`: `contract`, `cases`, `compare`, `annotate`, `report`, `adjudicate` |
| Adapter: train | `train/` |
| Adapter: evaluate | `adapters/inspect_ai/`, `eval/run`, `eval/record` |
| Adapter: serve and measure | `quant/`, `perf/` |
| Pack: `mcp-tool-use` | `packs/mcp_tool_use/`, `eval/tools`, `eval/scorers`, `eval/generate`, `eval/tasks/`, `dataset/`, `register/` |
| Surface | `surface/` |

## Naming a pack or an adapter

[`src/mlops/roles.py`](../src/mlops/roles.py) lists the packs and adapters and gives each an
identity: a name and a version of ours. `mlops --versions` prints them, with the installed
version of each adapter's engine.

| Kind | Name | Package | Names the code in |
| :--- | :--- | :--- | :--- |
| Pack | `mcp-tool-use` | `mlops.packs.mcp_tool_use` | `eval/tools`, `eval/scorers`, `eval/generate`, `eval/tasks/mcp_tooluse`, `dataset/`, `register/` |
| Adapter (evaluate) | `inspect-ai` | `mlops.adapters.inspect_ai` | `eval/run`, `eval/record` |

Both packages are façades: the code has not moved, and `mlops.packs.mcp_tool_use.scorers`
*is* `mlops.eval.scorers`. New code imports by role; the old paths keep working. The
training, serving and measuring adapters (`train/`, `quant/`, `perf/`) have a role in the
table above but no identity yet.

A pack's or adapter's version is bumped when results recorded under the old value stop
being comparable with results under the new one. It is not yet written on a run.

## What is enforced, and what is not

`uv run pytest tests/test_boundary.py` reads every import in `src/mlops/` (including the
ones written inside functions) and fails on one that goes against the table above, unless
it is named in `boundary.EXCEPTIONS`. It also fails on a named exception that no longer
crosses, so the list only shrinks.

Today's exceptions, each with what removes it:

| Importer | Imports | Removed when |
| :--- | :--- | :--- |
| `eval/adjudicate` (core) | `eval/tools` (pack) | `adjudicate check` calls the pack's checks |
| `eval/run` (adapter) | `eval/tools` (pack) | The pack prepares its own environment |
| `eval/run` (adapter) | `eval/tasks/mcp_tooluse` (pack) | `run` asks the selected pack for its task |
| `eval/record` (adapter) | `eval/scorers` (pack) | The pack hands scorer identities to the record |

**Not followed:** a module loaded by name at run time (`importlib.import_module`).
`cli.py` loads its subcommands that way, and the test does not read the names.

**Not enforced:** coupling that is not an import. Three core modules are MCP-shaped in what
they *contain*, and the test cannot see that:

| Module | What assumes tool use |
| :--- | :--- |
| `eval/contract` | `Dimension`, `FailureClass`, the required `EvalResult.tools` |
| `eval/cases` | `Expected` is tools, allowed and forbidden tools, arguments; `Case.servers` |
| `eval/adjudicate` | The checks on `Expected` and on server keys inside `check` |

These need a contract change (decision 7: a new schema version, never an edit), not an
import fix.

## Adding a module

Give it a role in `boundary.ROLES` if its package's role does not already fit. If the test
then reports a crossing, move the dependency to the right side of the boundary; add an
exception only with a sentence saying what will remove it.
