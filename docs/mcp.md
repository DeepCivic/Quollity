# MCP servers for driving the platform

`.mcp.json` at the repository root lists the MCP servers a team member's assistant can use on this
project (proposal §2, phase 5 of decision 51; decision 67). Claude Code reads it when started in the
repository and asks once before using a project server. Each one runs over stdio on your machine, pinned to
an exact version.

| Server | Version | Licence | Gives | Needs |
| :--- | :--- | :--- | :--- | :--- |
| `mlflow` | the vendored MLflow, with `fastmcp==3.4.11` | Apache-2.0 | Experiments, runs, traces, scorers, models, deployments: 45 tools (`MLFLOW_MCP_TOOLS=all`) | `make sync` |
| `filesystem` | `@modelcontextprotocol/server-filesystem@2.3.0` | MIT, moving to Apache-2.0 | Reading files under `data/`, `notebooks/` and `docs/`. Started with `--read-only` | Node 24 or newer, `npx` |
| `duckdb` | `mcp-server-duckdb==1.1.0` | MIT | SQL over Parquet and CSV, e.g. `SELECT * FROM 'data/…/*.parquet'` | `uvx` |

## Which record `mlflow` uses

`MLFLOW_TRACKING_URI` from the shell that starts the client, or `sqlite:///mlflow.db`, the project's own
record (a relative path: the client starts servers from the repository root). For the team server, set
`MLFLOW_TRACKING_URI=http://localhost:4180` and a `MLFLOW_TRACKING_TOKEN` in that shell; the server
inherits both. Telemetry to MLflow's maintainers is switched off (`MLFLOW_DISABLE_TELEMETRY`).

`all` includes tools that change the record (`delete_experiment`, `delete_run`, `delete_traces`) and tools
that build or serve a model (`serve_model`, `build_model_docker`). The client asks before each call unless you
allow a tool permanently. Set `MLFLOW_MCP_TOOLS=genai` (MLflow's default: traces and scorers only) in
`.mcp.json` to narrow it.

## Why these, and what they can write

- **fastmcp 3.4.11.** The vendored MLflow requires `fastmcp>=2.7.0,<4`, and it is not a project dependency.
  `uv run --with` adds it to a temporary environment beside `.venv`, not to `.venv` or `uv.lock`. That
  environment also has `mcp` 1.30.0, as fastmcp 3 requires, while the project pins `mcp==2.3.0`. This
  affects the MLflow server process only.
- **filesystem 2.3.0** is the newest release that is at least two weeks old. It declares Node 24 or newer.
- **duckdb** opens a scratch database at `.duckdb/scratch.duckdb`, which is ignored by git and created on
  first start. It is not read-only: the server's `--readonly` mode needs an existing database file, and
  DuckDB is not in the project's environment to create one. So a query can create tables there, and DuckDB's
  `COPY … TO` can write files wherever your user can. The client asks before each query.
- **Only the top package is pinned.** `npx` and `uvx` resolve each server's own dependencies at first start
  (e.g. duckdb's `duckdb>=1.1.3`), as decision 20 records for MCP images.

## Not here yet

- **Notebooks over MCP** (`datalayer/jupyter-mcp-server`, BSD-3-Clause, proposal §2). It edits notebooks
  through JupyterLab's real-time collaboration, so the notebook image needs `jupyter-collaboration`. That is
  a new dependency and a rebuild of about 5 GB, so it waits for the owner.
- **The platform's own server** (proposal §4) is a separate project.

## What has been checked

On the owner's machine, 2026-12-01: `mlflow` started with exactly this command and arguments against a
throwaway record. It answered MCP's `initialize` and listed 45 tools.

Not checked: `filesystem` and `duckdb` were not run here. Their packages were downloaded and read, for the
licence, the arguments and the `--read-only` flag. This machine's Node is 22, below what `filesystem` 2.3.0
declares. Nothing was checked through Claude Code itself or another MCP client.
