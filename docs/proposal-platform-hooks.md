# Proposal: storage and data hooks, MCP operability, an experiments surface

Status: **proposed**. Nothing here is decided; each choice that needs the owner is listed
under [Decisions needed](#decisions-needed). Licences below were read from each project's
GitHub repository on 2026-11-17, not from memory.

## The three gaps

| Gap | What exists today | What is missing |
| :--- | :--- | :--- |
| Storage and data | One DVC remote, `local` → `../.dvcstore`. `ingest/` reads Parquet against contracts and records identity (decision 23). MLflow artefacts go wherever `MLFLOW_TRACKING_URI` puts them | A way to name an outside store once (bucket, NAS, mounted drive) and have DVC, MLflow and `ingest` all use it |
| MCP operability | Vendored MLflow ships an MCP server (`packages/mlflow/mlflow/mcp/`). MCP servers in `tools/mcp/` are *evaluation subjects*, not operator tools | No configured set of servers the owner can use to drive the platform |
| Experiments surface | `mlops surface` reads and reviews. Decision 15 deferred launching jobs: "needs a job runner and, with it, authentication" | Notebooks, job launch onto compute, a leaderboard |

## 1. Storage and data hooks

**Mechanism: fsspec URLs as the one vocabulary.** DVC remotes, MLflow artefact stores and
pyarrow all accept fsspec-style URLs (`s3://`, `gs://`, `az://`, `sftp://`, local paths).
`fsspec` 2026.6.0, `s3fs` 2026.6.0 and `pyarrow` 26.0.1 are already in `uv.lock`, so the
mechanism adds no dependency for S3 or local stores.

- A committed `connections.yaml`: name, kind, URL, and a *reference* to a credential
  (environment variable name or keyring entry), never the credential.
- `mlops connect add|test|list` writes the matching `dvc remote add` entry, prints the
  `--artifacts-destination` for `mlflow server`, and lets `ingest` take
  `<connection>:<path>` as a source. Identity recording stays as decision 23 has it.
- A read-only **Connections** page on the surface: name, kind, reachable or not. No
  secrets cross the API.
- Data sources keep going through `ingest` contracts. An SMS collection would be one more
  contract-checked source, not a special case.

**Self-hosted object store, if wanted.** Candidates checked:

| Project | Licence | Note |
| :--- | :--- | :--- |
| `seaweedfs/seaweedfs` | Apache-2.0 | S3-compatible, active |
| `rclone/rclone` | MIT | Sync/mount bridge for backends fsspec lacks |
| `apache/opendal` | Apache-2.0 | Unified storage access library (Rust core, Python bindings) |
| `minio/minio` | AGPL-3.0 | **Excluded**: not permissive; repository archived |
| `treeverse/lakeFS` | Business Source License 1.1 | **Excluded**: not permissive. DVC already covers data versioning |

## 2. MCP operability (configuring, not building, servers)

A committed `.mcp.json` at the repo root, each server pinned to an exact version or commit
and, where it runs code, started the way decision 20 starts evaluation servers (podman,
stdio, `--rm`).

| Server | Licence | Gives the owner |
| :--- | :--- | :--- |
| `mlflow mcp run` (vendored) | Apache-2.0 | Experiments, runs, models, traces, scorers, deployments. Set `MLFLOW_MCP_TOOLS=all`; the default `genai` omits models and deployments |
| `modelcontextprotocol/servers` → `filesystem` | MIT, moving to Apache-2.0 (per its LICENSE) | Read and write within named directories (`data/`, a mounted store) |
| `ktanaka101/mcp-server-duckdb` | MIT | SQL over Parquet, locally or over S3 via DuckDB's httpfs |
| `datalayer/jupyter-mcp-server` | BSD-3-Clause | Drive notebooks and kernels (pairs with §3) |
| `awslabs/mcp` | Apache-2.0 | Only if AWS is a target |

**The DVC and `mlops` gap.** No maintained DVC MCP server exists (search found repositories
with 0–1 stars). MLflow's adapter turns click commands into MCP tools, but `dvc` and
`mlops` both use argparse, so it does not apply without code. Options are in
[Decisions needed](#decisions-needed).

**Safety defaults.** Read-only tool sets unless the owner enables writes per server. Every
server stdio or loopback-bound, matching the surface's no-auth stance.

## 3. An experiments surface (Kaggle / SageMaker shape)

What those products give, mapped to here:

| Capability | Proposed source | Licence |
| :--- | :--- | :--- |
| Notebook workspace | **JupyterLab** + **JupyterHub** (multi-user, container spawners), or **marimo** (notebooks stored as `.py`, so they diff and review like code) | BSD-3-Clause / Apache-2.0 |
| Launch a job onto compute | **SkyPilot**: one YAML task runs on the local host, SSH nodes, Kubernetes or a cloud GPU. The task is an ordinary `uv run mlops train` (or `eval`, `quantise`), so the record is written exactly as today | Apache-2.0 |
| Heavier distributed compute | Ray (only if one job outgrows one node) | Apache-2.0 |
| Pipelines / scheduling | Not proposed: DVC stages already describe dependencies. Prefect, Dagster, Metaflow, ZenML are all Apache-2.0 if that changes | — |
| Authentication | MLflow's vendored basic-auth app (`packages/mlflow/mlflow/server/auth/`) or JupyterHub's authenticator as the identity for the surface | Apache-2.0 / BSD-3-Clause |
| Competitions and leaderboard | **Built on what exists, no fork**: an adjudicated case set is the competition, each evaluation run is a submission, contract v2 aggregates rank them, `compare` gives the interval and p-value | — |
| Datasets tab | Surface page over `data/*.dvc` sidecars, `ingest` contracts and connections | — |

Lifting decision 15's deferral needs both a job runner and authentication. The surface
stays stateless: job state lives in SkyPilot, results in MLflow. New endpoints would be
`POST /api/jobs` (submit), `GET /api/jobs` (read SkyPilot's queue).

Not adopted: `dstackai/dstack` (MPL-2.0, file-level copyleft, not permissive);
`kubeflow/notebooks` (Apache-2.0, but requires Kubernetes and the repository is small).

## Fork or depend

The architecture review expects OSS to be forked and evolved. Proposed rule: **depend on an
exact pin until a local change is needed; vendor under `packages/` (with `PROVENANCE.md`,
`NOTICE` and `src/mlops/__init__.py` updated together) at the first change.** Likely first
fork: SkyPilot or the notebook layer, if the surface needs to embed them. Each new
dependency is ask-first under `AGENTS.md`.

## Phasing

1. Connections file, `mlops connect`, DVC/MLflow wiring, read-only Connections page.
2. `.mcp.json` with the MLflow, filesystem and DuckDB servers, read-only.
3. Authentication on the surface; datasets tab; leaderboard over existing evaluation runs.
4. Job launch through SkyPilot; notebook workspace; Jupyter MCP server.

Each phase is one concern and records its choice in `docs/decisions.yaml`.

## Decisions needed

1. **Compute targets**: the podman host only, SSH nodes, a cloud (which), or Kubernetes.
   This decides whether SkyPilot is worth its weight or plain podman jobs suffice.
2. **Storage targets**: which backends (S3-compatible bucket, the DeepCivic drive, a NAS),
   and whether to self-host an object store.
3. **DVC and `mlops` over MCP**: (a) the agent runs the CLIs in a shell, no server;
   (b) a generic shell MCP server, scoped by allow-list; (c) wrap the CLIs with a thin
   adapter, which is building a server and so out of the stated scope.
4. **Notebook layer**: JupyterLab/JupyterHub (ecosystem, multi-user) or marimo
   (reviewable `.py` files, single-user).
5. **Who uses the surface**: only the owner (loopback + tunnel stays enough) or other
   people (authentication becomes phase 1, not 3).
