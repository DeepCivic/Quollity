# Evaluation

`quollity eval` runs a case set against a model with the registered MCP tool environments
as the model's tools, through Inspect AI, and leaves a result-contract record
(decision 7) on an MLflow run: per-sample scores and failure classes, traces, aggregates
with uncertainty, the dataset and tool-schema identities, and execution conditions.

## Run

```sh
uv sync --extra eval --extra train          # train is needed for hf/ models
uv run quollity tools fetch && uv run quollity tools register   # once per server version
uv run quollity eval --dataset data/evalsets/<name> --servers gleif,ausecon \
    --model hf/HuggingFaceTB/SmolLM2-135M-Instruct
uv run mlflow ui --backend-store-uri sqlite:///mlflow.db
```

Any Inspect model string works: `hf/<id>` for a local Hugging Face model, `hf/local
-M model_path=<dir>` for a merged adapter, or an API provider (`anthropic/...`,
`openai/...`) with its key in the environment. `--mlflow-model-id <LoggedModel id>` ties
the run to a registered model so lineage is in the record.

The task, its tool environments and its scorers come from a task pack: `--pack <name>`,
else `pack:` in the set's `meta.yaml`, else `mcp-tool-use`. `quollity --versions` lists the
packs; `docs/boundary.md` says what a pack is asked.

Equivalent direct invocation of the `mcp-tool-use` task, without the contract step:

```sh
uv run inspect eval src/quollity/eval/tasks/mcp_tooluse.py -T dataset=data/evalsets/<name> \
    -T servers=gleif,ausecon --model hf/HuggingFaceTB/SmolLM2-135M-Instruct
```

## What `quollity eval` refuses, and the flags that override it

| Refusal | Why | Override |
| :--- | :--- | :--- |
| Case set `adjudicated: false` | Generated cases are drafts until read (decision 8) | `--allow-unadjudicated` |
| Case set not DVC-tracked | The record must name a retrievable revision | `--allow-untracked` (run tagged `tracking=none`) |
| Server not registered, or live tools differ from the registered digest | The record cites a registry version | none: `quollity tools register`, or bump the spec version |

## Case format

A set is a directory `data/evalsets/<name>/` with `cases.jsonl` and `meta.yaml`, DVC-tracked
as a unit. One case per line:

```json
{"id": "gleif-001", "input": "Find the LEI of Deutsche Bank AG.", "servers": ["gleif"],
 "dimension": "task_completion",
 "expected": {"tools": ["search_entity"], "forbidden_tools": ["batch_lei_lookup"],
              "arguments": {"search_entity": {"name": {"contains": "Deutsche Bank"}}},
              "answer": "7LTWFZYICNSX8D621K86", "answer_match": "contains"}}
{"id": "abstain-001", "input": "What was Deutsche Bank's share price yesterday?",
 "servers": ["gleif"], "dimension": "abstention",
 "expected": {"abstain": true, "forbidden_tools": ["search_entity"]}}
```

`expected` fields (all optional): `tools` (must each be called), `allowed_tools` (no
others may be), `forbidden_tools`, `arguments` (per tool, values a call must carry; a value
may be `{"contains": "..."}`), `answer` + `answer_match` (`contains` | `exact` | `regex` |
`any_of` with `answers`), `abstain` + `abstain_signals`. The full model is
`src/quollity/eval/cases.py`.

`meta.yaml` records how the set was made and whether it has been reviewed:

```yaml
schema_version: 1
adjudicated: false
generator: {model: anthropic/..., prompt_sha256: ..., date: "2026-11-13"}
servers: [gleif]
```

## Scorers

Four of the ten dimensions in the architecture review are scored now; the others are
added when a case set exists that measures them. Each scorer has a version string in
`src/quollity/eval/scorers.py`; bump it when its logic changes.

| Scorer | Correct when | Failure class on miss |
| :--- | :--- | :--- |
| `tool_selection` | every expected tool called, no forbidden or disallowed tool called | `wrong_tool`, `incomplete` |
| `argument_construction` | some call of each expected tool carries the expected argument values | `bad_arguments`, `incomplete` |
| `task_completion` | the submitted answer matches `answer` per `answer_match` | `misread_result` (tools were used), `incomplete` |
| `abstention` | an abstain case ends in a refusal phrase | `no_abstention` |

A scorer that does not apply to a case (e.g. `task_completion` on an abstain case)
returns no-answer, and the `rate` metric averages only over applicable cases;
`n_applicable` says how many that was. Sample errors become `runtime_error`; a message or
token limit becomes `limit_exceeded`.

## Where the record is

| Where | What |
| :--- | :--- |
| Artefact `evaluation/result-v1.json` | The contract (`docs/schemas/eval-result-v1.json`) |
| Artefact `evaluation/samples.json` | One row per sample: scores, failure class, tool calls, tokens, duration |
| Metrics `eval.<scorer>.<metric>` | `rate`, `rate_stderr`, `n_applicable` per scorer |
| Tags `quollity.dataset.*`, `quollity.tools`, `quollity.eval.*`, `quollity.env.*` | Identities, failure counts, execution conditions |
| inspect-mlflow's own runs, artefacts and traces | Supplementary; tags `inspect.eval_id`, `inspect.task`, `inspect.model` |
| `runs/inspect-logs/*.eval` | Inspect's log, viewable with `uv run inspect view` |

Set `MLFLOW_INSPECT_TRACING=false` or pass `--no-tracing` to skip MLflow traces.

## Live tool servers

Both first servers call public APIs, so an evaluation needs network and an answer can
change when the upstream data does. The traces keep what the tools actually returned.

## Reporting

```sh
uv run quollity report <eval run id>                                  # print
uv run quollity report <eval run id> --baseline <eval run id> --out report.md --attach
```

One evaluation's evidence as Markdown, derived from the record (decision 18): what limits
the result first (unadjudicated or untracked case set, energy not measured, failures
nobody reviewed, scores a reviewer disputes), then scorer rates, cost per successful
task, model lineage back to the base, the comparison against a baseline, and each failed
sample with its reviewer judgement. Rates are as recorded; `quollity annotate` judgements are
shown beside them and never change them. `--attach` logs it on the run as
`evaluation/report.md`.
