# Adjudication and case quality

Generated cases are drafts until a person has read them (decision 8). `quollity adjudicate`
is how that reading is recorded, and the record lives in the case set itself (decision 12):
no labeling service, nothing outside the DVC-tracked directory.

```sh
uv run quollity adjudicate check data/evalsets/<name>          # structure, contradictions, tool names
uv run quollity adjudicate status data/evalsets/<name>         # verdict counts, pending ids
uv run quollity adjudicate accept data/evalsets/<name> --reviewer you gleif-001 gleif-002
uv run quollity adjudicate reject data/evalsets/<name> --reviewer you gleif-003 --note "answer is stale"
uv run quollity adjudicate apply  data/evalsets/<name> --reviewer you --verdicts verdicts.jsonl
uv run quollity adjudicate finalise data/evalsets/<name> --reviewer you
uv run dvc add data/evalsets/<name> && git commit
```

## What a verdict does

| Verdict | Effect on the case | Where it goes |
| :--- | :--- | :--- |
| `accept` | `adjudicated: true` | stays in `cases.jsonl` |
| `edit` | replaces `expected` and/or `input`, then as accept; the edited fields are listed | stays in `cases.jsonl` |
| `reject` | removed from the set | appended to `rejected.jsonl` with the verdict, so what was discarded is still evidence |
| `flag` | clears any verdict, keeps a note; the set is no longer adjudicated | stays in `cases.jsonl` with `metadata.adjudication.flags` |

Each case carries `metadata.adjudication = {verdict, reviewer, date, note}`. `finalise`
refuses while any case lacks `accept` or `edit`, and otherwise writes `adjudicated: true`
plus a summary into `meta.yaml`. That is the flag `quollity eval` checks. Any later verdict
sets it back to `false` until `finalise` runs again, so a set cannot be half-reviewed and
still pass.

`apply` takes one JSON object per line, `{"id": ..., "verdict": ..., "note": ...}`, with
`expected` and `input` allowed on an `edit`. The surface (`quollity surface`, docs/surface.md)
drives these same functions from a page.

## What `check` looks for

Errors (exit status 1): a case that cannot be scored (no tools, arguments, answer or
abstention expected); `any_of` without `answers`; an invalid regex; a server with no spec
in `tools/mcp/`; a tool both expected and forbidden, or expected but not allowed; and,
when the MLflow MCP registry is reachable, a tool name the named servers do not advertise
or an argument the tool's input schema does not have. Warnings: duplicate inputs, an
abstain case that also expects an answer, arguments for a tool not in `tools`, no
abstention cases at all. Info: dimension coverage and the adjudication tally.

`check` on a `train.jsonl` runs the SFT checks instead: valid JSON, a `messages` list,
known roles, last turn by the assistant, empty content, duplicates.

## Why not Argilla or MLflow's review app

MLflow's labeling sessions and review queues in the vendored tree are Databricks-only
(`mlflow.genai.labeling` imports `databricks.agents`). Argilla needs its own server with
Elasticsearch and a database. For one reviewer and sets of tens to low hundreds of cases,
a verdict per line in the tracked file is the whole requirement, and it is already
versioned, diffable and in the evaluation record (`dataset.meta`). Decision 12 names what
would reopen the question: a second reviewer whose agreement must be measured, or sets
large enough that a file is no longer reviewable.

## Annotation: review after an evaluation

Adjudication happens before a set is used. Reading the failures of an evaluation is the
second look, and its findings are written back with `quollity annotate` (decision 17):

```sh
uv run quollity annotate add <eval run id> <sample id> --judgement agree --reviewer you
uv run quollity annotate add <eval run id> <sample id> --judgement scorer_wrong --reviewer you --note "answer was right"
uv run quollity annotate add <eval run id> <sample id> --judgement case_wrong --reviewer you --note "expected answer is stale"
uv run quollity annotate list <eval run id>
```

Each judgement is appended to `evaluation/annotations.json` on the run, with the failure
class and scores as they were recorded. `result-v1.json` is never edited. `case_wrong`
also flags the case in its set, so the set is no longer adjudicated and `quollity eval`
refuses it until the case is accepted, edited or rejected and the set finalised again.
`--trace-id` additionally logs the judgement on that MLflow trace as human feedback.
