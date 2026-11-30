# Model lineage

Every model in the record is an MLflow LoggedModel with two tags (decision 5):

| Tag | Values | Meaning |
| :--- | :--- | :--- |
| `quollity.lineage.kind` | `base`, `finetuned`, `quantised` | What kind of artefact this is |
| `quollity.lineage.parent` | a LoggedModel id, or empty | The model this was derived from |

`quollity train` creates the base as an external LoggedModel (`quollity.hf.id`,
`quollity.hf.revision`) and the adapter as a LoggedModel whose parent is the base
(`quollity.hf.base_id`, `quollity.hf.base_revision`, `quollity.dataset.hash`). The run that
produced them carries `quollity.model_id` and `quollity.base_model_id`. `quollity quantise` creates
a quantised LoggedModel (`quollity.lineage.kind=quantised`) whose parent is the adapter whose
merge went in, or the base when quantising a base directly (docs/quantisation.md).

## From adapter to evaluation

```sh
uv run quollity merge --model-id <adapter LoggedModel id> --out runs/merged/<name>
uv run quollity eval --model hf/local -M model_path=runs/merged/<name> \
    --mlflow-model-id <adapter LoggedModel id> --dataset data/evalsets/<set> --servers gleif,ausecon
```

The evaluation run then has `quollity.model_id` and the contract's `model.lineage_kind`,
so a search such as `tags.quollity.model_id = '<id>'` returns every evaluation of that model.

## Comparing two evaluations

```sh
uv run quollity compare <baseline run id> <candidate run id> --attach
```

Pairs samples by id and epoch, reports per-scorer rates, the difference with a bootstrap
95% confidence interval, and McNemar's exact test on discordant pairs for binary scorers.
`--attach` logs the comparison onto the candidate run as `evaluation/compare-vs-<a>.json`
with tag `quollity.compared_to`. Pairwise only; multi-model statistics are deferred (decision 9).

## Finding things in the MLflow UI

- Models tab: LoggedModels with their tags; filter on `quollity.lineage.kind`.
- Experiments: training runs under the config's `experiment`; evaluation runs under
  `--experiment` (default `mcp-eval`), with inspect-mlflow's own run beside ours when
  it created one (same run, since the contract is attached to it).
- Traces: per-sample model and tool calls, when tracing was on.
