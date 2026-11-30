# data/

DVC-tracked datasets. Blobs live in the local remote (`.dvcstore/`, gitignored); this
directory holds only the `.dvc` sidecars that pin each dataset's content hash, which is
what a run records as its dataset identity (decision 5).

## Add a dataset

```sh
uv run dvc add data/<name>          # writes data/<name>.dvc and stages it (core.autostage)
git commit -m "Add dataset <name>"  # the sidecar is the pin
uv run dvc push                     # blobs to the local remote
```

## Retrieve on another checkout

```sh
uv run dvc pull data/<name>
```

## Layout conventions

- `data/sft/<name>/` — supervised fine-tuning sets, one JSONL file per split, each line
  `{"messages": [{"role": ..., "content": ...}, ...]}` (TRL's conversational format).
- `data/evalsets/<name>/` — evaluation cases (`cases.jsonl`) plus `meta.yaml` recording how
  they were produced and whether they have been adjudicated. Format in `docs/evaluation.md`.
- `data/prompts/` — generation briefs for `quollity generate`. Small text, committed to git
  directly rather than through DVC; see `data/prompts/README.md`.

Fixtures used only to prove the tooling runs live under `tests/fixtures/`, not here.
