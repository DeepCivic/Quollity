# MLOps

A private combined distribution of [DVC](https://github.com/iterative/dvc) and
[MLflow](https://github.com/mlflow/mlflow), vendored as source under `packages/`.

```sh
uv sync                 # installs mlops + dvc + mlflow (editable, from packages/)
uv run dvc --version
uv run mlflow --version
uv run python -c "import mlops; print(mlops.versions())"
```

Both projects keep their own import names and CLIs. See `PROVENANCE.md` for the fork
points and local modifications, and `NOTICE` for licensing.

## MLflow web UI

The MLflow UI is a JS app in `packages/mlflow/mlflow/server/js` and isn't built in
the source tree. To build it:

```sh
cd packages/mlflow/mlflow/server/js && yarn install && yarn build
```

## Where this is going

`docs/architecture-review-2026-11.md` is the peer review of the intended model engineering,
training and evaluation capability (MLflow as the experimental record, DVC for provenance,
Inspect AI for MCP/tool-use evaluation). The commitments it makes are recorded as decisions
4–9 in `docs/decisions.yaml`; `src/mlops/` is where the engineering layer is built.
