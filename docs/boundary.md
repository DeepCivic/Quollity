# The boundary: core, adapters, packs, surface

MCP tool use is the first thing this project trains and evaluates for, not the only thing.
The code under `src/quollity/` is sorted into four roles so that a second kind of task can be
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

The assignment is data, in [`src/quollity/boundary.py`](../src/quollity/boundary.py) (`ROLES`).
That file is the source; this table is a reading of it, and
`tests/test_boundary.py` fails if a module under `src/quollity/` has no role.

| Role | Modules |
| :--- | :--- |
| Core | `provenance`, `tracking`, `data`, `cli`, `roles`, `bundle`, `containers`, `notebook`, `ingest/`; in `eval/`: `contract`, `cases`, `compare`, `annotate`, `report`, `adjudicate` |
| Adapter: train | `train/` |
| Adapter: evaluate | `adapters/inspect_ai/`, `eval/run`, `eval/record` |
| Adapter: serve and measure | `quant/`, `perf/` |
| Pack: `mcp-tool-use` | `packs/mcp_tool_use/`, `eval/tools`, `eval/scorers`, `eval/generate`, `eval/tasks/`, `dataset/`, `register/` |
| Surface | `surface/` |

## Naming a pack or an adapter

[`src/quollity/roles.py`](../src/quollity/roles.py) lists the packs and adapters and gives each an
identity: a name and a version of ours. `quollity --versions` prints them, with the installed
version of each adapter's engine.

| Kind | Name | Package | Names the code in |
| :--- | :--- | :--- | :--- |
| Pack | `mcp-tool-use` | `quollity.packs.mcp_tool_use` | `eval/tools`, `eval/scorers`, `eval/generate`, `eval/tasks/mcp_tooluse`, `dataset/`, `register/` |
| Adapter (evaluate) | `inspect-ai` | `quollity.adapters.inspect_ai` | `eval/run`, `eval/record` |

Both packages are façades: the code has not moved, and `quollity.packs.mcp_tool_use.scorers`
*is* `quollity.eval.scorers`. New code imports by role; the old paths keep working. The
training, serving and measuring adapters (`train/`, `quant/`, `perf/`) have a role in the
table above but no identity yet.

A pack's or adapter's version is bumped when results recorded under the old value stop
being comparable with results under the new one. An evaluation run carries both, as the
tags `quollity.pack` (`mcp-tool-use@1`) and `quollity.adapter.evaluate` (`inspect-ai@1`).

## What a pack is asked

`quollity eval` and `quollity adjudicate check` choose a pack (`--pack`, else `pack:` in the case
set's `meta.yaml`, else `mcp-tool-use`) and ask its hooks module five things
(`roles.PackHooks`). They know nothing else about the task.

| Hook | Asked by | For |
| :--- | :--- | :--- |
| `environments(options)` | `eval/run` | The verified tool environments the record cites. It raises to stop a run |
| `inspect_task(dataset, options)` | `eval/run` | The Inspect task for the case set |
| `scorer_identities()` | `eval/record` | Name, version and dimension of each scorer |
| `check_case(case)` | `eval/adjudicate` | Findings on one case |
| `check_set(cases, registry)` | `eval/adjudicate` | Findings that need the whole set or an outside registry |

`options` is what the command was given (`servers`, `message_limit`,
`allow_unadjudicated`). A pack reads what it knows and ignores the rest.

## What is enforced, and what is not

`uv run pytest tests/test_boundary.py` reads every import in `src/quollity/` (including the
ones written inside functions) and fails on one that goes against the table above, unless
it is named in `boundary.EXCEPTIONS`. It also fails on a named exception that no longer
crosses, so the list only shrinks.

There are no exceptions today. The four that existed when the test was written (`adjudicate`
and `run` importing `eval/tools`, `run` importing the MCP task, `record` importing
`eval/scorers`) went when the seams below landed.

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
import fix. The result contract has one: version 2, below. `cases` and `adjudicate` do not
yet.

## The result contract, version 2

Every evaluation run carries two records: `evaluation/result-v1.json`, as before, and
`evaluation/result-v2.json` (`eval/contract_v2`, schema in
`docs/schemas/eval-result-v2.json`). Version 2 holds what any evaluation has, says which
pack and adapter produced it, and puts what one pack owns in a **facet** under that pack's
name:

| In the core of v2 | In the `mcp-tool-use` facet (version 1) |
| :--- | :--- |
| `pack`, `adapter`, `model`, `dataset`, `framework`, `execution` | `data.tools`: the verified tool environments |
| `scorers`: name and version | `data.dimensions`: scorer name to tool-use dimension |
| `samples[].outcome`: `pass`, `fail`, `error` or `limit` | `samples[].facets`: `failure` (the v1 failure class) and `tool_calls` |
| `samples[]` scores, tokens, duration, trace; `aggregates` | |

The core stores a facet and never reads inside it. A sample may only carry a facet the
result declares, because the declaration is where the facet's version is.

Version 2 is derived from the version 1 record of the same run (`contract_v2.from_v1`),
with no clock and no outside state. Nothing reads it yet: `compare`, `report`, `annotate`
and the surface still read version 1, and the run's `quollity.schema_version` tag still says
`1`. A pack's hooks module adds a facet by defining `facet(result)`; without it the record
has none.

## Adding a module

Give it a role in `boundary.ROLES` if its package's role does not already fit. If the test
then reports a crossing, move the dependency to the right side of the boundary; add an
exception only with a sentence saying what will remove it.

## The second-pack test

The brief's test of all this was: *a second task pack can be added without changing the
core.* `tests/test_second_pack.py` puts it to the code with `exact-answer`, a pack that
lives under `tests/fixtures/packs/` and asks a question with no tools. It is a test
fixture, not the project's second pack; which task that is has not been chosen.

**What held.** With no change under `src/`, the pack is chosen from its case set's
`meta.yaml`, runs through `quollity eval`, is recorded under its own name with a version 2
record that has no facet and nothing of MCP in it, bundles and verifies, and has its own
rule applied by `adjudicate check` with none of the tool-registry checks. A real pack adds
one line outside its own package: its name in `roles._PACKS`.

**What did not.** Six places where the core still spoke MCP to it. The test pins each one,
so that fixing one fails an assertion that is then deleted:

| # | Where | What happens to a non-tool pack | Would be fixed by |
| :--- | :--- | :--- | :--- |
| 1 | `contract` v1 | A plain wrong answer is recorded as failure class `unclassified` | Retiring v1 as the source of v2 |
| 2 | `contract` v1 | Each scorer must name one of ten tool-use dimensions | The same |
| 3 | `record.attach` | The run is tagged `quollity.tools: none` | Moving that tag to the pack |
| 4 | `adjudicate.check` | Warns that "the abstention scorer will measure nothing" | Moving the coverage checks to the pack |
| 5 | `cases` | `Expected` offers tools, allowed and forbidden tools, arguments; `Case` offers `servers` | A cases format with pack-owned expectations |
| 6 | `eval/tasks/mcp_tooluse` | The refusal to run an unreviewed set (decision 8) is inside the first pack's task, so another pack's unreviewed set runs unrefused | Moving the refusal into `eval/run` |

Item 6 is the one that changes what a run means, not only how it is labelled: a rule that
reads as general is enforced for one pack only.
