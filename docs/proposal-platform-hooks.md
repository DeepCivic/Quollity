# Proposal: storage and data hooks, MCP operability, an experiments surface

Status: **accepted** as the plan on 2026-11-18 (decision 51), after the owner's answers below.
Each phase records its own decision when it starts. Licences were read from each project's
GitHub repository on 2026-11-17 and 2026-11-18, not from memory.

## The owner's answers

| Question | Answer | What it fixes in this proposal |
| :--- | :--- | :--- |
| Compute | Local or a cloud provider, either optional | Two job backends behind one interface (§3) |
| Storage | Local or a cloud provider, either optional | Connections cover local paths and S3, GCS, Azure (§1) |
| DVC and `quollity` over MCP | Design the server here; it is built as a separate project | §4 is that design |
| Notebooks | Whichever is permissive enough to redistribute | JupyterHub + JupyterLab (§3) |
| Users | A team; projects are shared | Team workspaces with shared projects (§5) |
| Sign-in provider | Keycloak, for now | One OIDC front for every web service (§5) |
| Tracking database | Open to a suggestion | PostgreSQL with the pg8000 driver, proposed (§5) |
| Cloud credentials | Logins are for attribution and permissions; a small group, not to be over-engineered | One set of cloud credentials per team, held by the job backend (§5) |

"Projects are shared" is read as: every member of a team can see and edit every project in
that team; there are no private per-user projects. If that reading is wrong, §5 changes.

## The three gaps

| Gap | What exists today | What is missing |
| :--- | :--- | :--- |
| Storage and data | One DVC remote, `local` → `../.dvcstore`. `ingest/` reads Parquet against contracts and records identity (decision 23) | Naming an outside store once and having DVC, MLflow and `ingest` all use it |
| MCP operability | Vendored MLflow ships an MCP server (`packages/mlflow/mlflow/mcp/`). Servers in `tools/mcp/` are evaluation subjects | Servers a team member can use to drive the platform |
| Experiments surface | `quollity surface` reads and reviews, loopback only. Decision 15 deferred job launch: "needs a job runner and, with it, authentication" | Notebooks, job launch, a leaderboard, more than one user |

## 1. Storage and data: connections

**fsspec URLs are the one vocabulary.** DVC remotes, MLflow artefact stores and pyarrow
all accept them. Every backend the answers need is already in `uv.lock`:

| Target | URL | Library (locked version) |
| :--- | :--- | :--- |
| Local disk, mounted drive, NAS | `/path` or `file://` | fsspec 2026.6.0 |
| AWS S3 or any S3-compatible store | `s3://` | s3fs 2026.6.0 |
| Google Cloud Storage | `gs://` | gcsfs 2026.7.0 |
| Azure Blob | `az://` | adlfs 2026.8.0 |

- A committed `connections.yaml` per project: name, kind, URL, and a *reference* to a
  credential (environment variable or keyring entry), never the credential.
- `quollity connect add|test|list` writes the matching `dvc remote add`, gives the MLflow
  server its `--artifacts-destination`, and lets `ingest` read `<connection>:<path>`.
  Identity recording stays as decision 23 has it.
- A Connections page on the surface: name, kind, reachable or not. No secret crosses the
  API.
- An SMS collection, when one exists, is one more contract-checked `ingest` source.

**Self-hosted object store, optional:** SeaweedFS (Apache-2.0, S3-compatible). Excluded:
MinIO (AGPL-3.0, repository archived) and lakeFS (Business Source License 1.1).

## 2. MCP operability with existing servers

A committed `.mcp.json`, each server pinned exactly, run over stdio:

| Server | Licence | Gives a team member |
| :--- | :--- | :--- |
| `mlflow mcp run` (vendored), `MLFLOW_MCP_TOOLS=all` | Apache-2.0 | Experiments, runs, models, traces, scorers, deployments |
| `modelcontextprotocol/servers` → `filesystem` | MIT, moving to Apache-2.0 | Files under named directories |
| `ktanaka101/mcp-server-duckdb` | MIT | SQL over Parquet, local or over object storage |
| `datalayer/jupyter-mcp-server` | BSD-3-Clause | Notebooks and kernels on the team's JupyterHub |
| The platform server (§4) | Chosen by that project | Connections, data, jobs, case sets, leaderboard |

## 3. Experiments surface

### Compute: two backends, one interface

| Backend | Runs on | Source |
| :--- | :--- | :--- |
| `local` | The host's podman, the way decision 20 already runs MCP servers | Existing pattern, no new dependency |
| `cloud` | AWS, GCP, Azure and 20+ other providers, Kubernetes or Slurm | SkyPilot, Apache-2.0 |

A job is an ordinary `uv run quollity train` (or `eval`, `quantise`, `perf`) with a config
and a connection, so the record reaches MLflow exactly as today whichever backend ran it.
The surface stays stateless: job state lives in podman or SkyPilot, results in MLflow.
SkyPilot can also reach local hardware, but only through Kubernetes or Slurm (its README's
supported list); the `local` backend exists so a single host needs neither.

### Notebooks: JupyterHub + JupyterLab

Both BSD-3-Clause: redistribution is allowed with the copyright notice and licence kept.
marimo (Apache-2.0) also allows redistribution, but it serves one user, and the answers
ask for a team; JupyterHub is the multi-user server. DockerSpawner (BSD-3-Clause) gives each
member a container; the project directories are mounted shared, not per user.
JupyterLab bundles third-party JavaScript whose licences I have not audited; that audit
belongs to the phase that adopts it.

### Pages added to the surface

| Page | Shows | Writes |
| :--- | :--- | :--- |
| Projects | The team's projects (§5) | Create a project |
| Datasets | `data/*.dvc` sidecars, `ingest` contracts, connections | Nothing |
| Jobs | Queue and status across both backends; link to the run | Submit, cancel |
| Leaderboard | An adjudicated case set as the competition; each evaluation run against it is an entry, ranked on contract v2 aggregates, with `compare`'s interval and p-value | Nothing |
| Notebooks | Link into JupyterHub for the project | Nothing |

## 4. Design for the platform MCP server (separate project)

**Purpose.** Expose the platform's own verbs. Anything MLflow's server already does
(querying runs, experiments, models, traces) is left to it, not repeated.

**Shape.**
- Depends on `quollity` at an exact version and calls the same Python functions the CLI and
  the surface call; it never shells out to `quollity` or `dvc`. One behaviour on all three
  surfaces.
- Python, on the official SDK `modelcontextprotocol/python-sdk` (MIT; `mcp==2.3.0` is
  already locked here). FastMCP (Apache-2.0) is the alternative MLflow uses.
- Two transports: stdio for one person on their own machine; streamable HTTP for the team,
  behind the same identity as the surface (§5).
- Acts as the calling user. No shared service account; MLflow's permissions decide what a
  call may do.

**Tools.** Each carries MCP's `readOnlyHint` or `destructiveHint` so the client can ask
before acting.

| Group | Tool | Kind |
| :--- | :--- | :--- |
| connections | `list`, `test` | read |
| data | `list_datasets`, `status` (sidecar vs workspace), `check` (source against an `ingest` contract) | read |
| data | `pull`, `track` (writes the `.dvc` sidecar and pushes blobs; never commits git) | write |
| jobs | `submit` (kind, config, connection, backend `local`/`cloud`, resources), `status`, `logs` | write / read |
| jobs | `cancel` | destructive |
| evalsets | `list`, `get`, `check` | read |
| evalsets | `verdict` (accept, flag, reject), `finalise` | write / destructive |
| runs | `annotate`, `report`, `bundle_export` | write |
| leaderboard | `get` (case set) | read |

**Resources.** `quollity://projects`, `quollity://connections`, `quollity://evalsets/{name}`,
`quollity://runs/{id}/result-v2`, `quollity://jobs/{id}/log`.

**Rules it keeps.**
- Write tools are off unless the server is started with them enabled.
- No tool returns a credential; connection tools return names and reachability only.
- Git commits stay with the person: `track` and `finalise` return what to commit.
- Every write it makes to MLflow is tagged with the user and `quollity.via=mcp`.
- Model and checkpoint loading happens inside jobs, not in the server, so the server
  never deserialises an artefact.

## 5. Teams and shared projects

The vendored MLflow already has the parts (`packages/mlflow/mlflow/server/auth/`,
`MLFLOW_ENABLE_WORKSPACES`):

| Concept here | MLflow mechanism |
| :--- | :--- |
| Team | A workspace |
| Member | Workspace role `USE`: access, create resources, receive the default permission |
| Team admin | Workspace role `MANAGE`: everything `USE` has, plus user and role administration |
| Shared project | Experiments in the workspace, with the default permission set so every member can edit |

Logins exist for two things only: attributing a change to a person, and the member/admin
split above. Nothing finer is proposed for a small group.

### Sign-in: Keycloak (Apache-2.0)

| Service | How it meets Keycloak |
| :--- | :--- |
| JupyterHub | OAuthenticator's generic OIDC authenticator (BSD-3-Clause); configuration only |
| Surface, MLflow server | oauth2-proxy (MIT) in front of both, doing the OIDC exchange with Keycloak and passing the verified user on |
| MLflow's permissions | MLflow has no built-in OIDC. Its auth config takes a pluggable `authorization_function` (`packages/mlflow/mlflow/server/auth/config.py`); a short function of ours reads the user oauth2-proxy verified and maps it to an MLflow user. That function lives in `src/quollity/`, not in `packages/` |
| Platform MCP server (HTTP) | A Keycloak-issued bearer token, checked by the same proxy |

With this, the surface stops being loopback-only for a team deployment and still stores
nothing: it forwards the user to MLflow, which enforces permissions. Decision 15's "no
authentication" stance gets a new record that supersedes it; the old one is not edited.

### If MLflow's auth gets in the way

The owner's direction (2026-11-18): if MLflow's auth obstructs this, take it apart. The
steps below go from least to most change to vendored code; each is taken only when the one
before it fails, and the failure is written down when it happens.

| Step | Change | Touches `packages/`? |
| :--- | :--- | :--- |
| 1 | The pluggable `authorization_function` above | No |
| 2 | Our own auth app. MLflow chooses its auth app by entry point (`[project.entry-points."mlflow.app"]`, where `basic-auth = "mlflow.server.auth:create_app"`) and `mlflow server --app-name`. We register an `quollity` app from our own `pyproject.toml` that reuses the parts of `mlflow.server.auth` that fit and replaces the rest | No |
| 3 | Modify `packages/mlflow/mlflow/server/auth/` directly: replace basic auth with OIDC checked against Keycloak, cut what we do not use, keep the workspace and role model if it still serves | Yes |

At step 3 every change is listed under **Changes made to the upstream sources** in
`PROVENANCE.md` in the same commit, as `AGENTS.md` requires. Size to expect: the auth
package is about 14,500 lines, 10,200 of them in `__init__.py`. The cost is drift: each
re-vendor of MLflow has to carry the modified auth forward by hand, which is why step 2
comes first.

### Tracking database: PostgreSQL with pg8000 (proposed)

| Option | Buys | Costs |
| :--- | :--- | :--- |
| **PostgreSQL + pg8000** (proposed) | Concurrent writers: several members, cloud jobs and the auth tables at once. PostgreSQL's own licence and pg8000 (BSD-3-Clause, 1.31.6, released 2026-10-26) both allow redistribution | One more service to run and back up. pg8000 is pure Python and less common under MLflow than psycopg; I have not verified that MLflow's migrations run cleanly on it |
| PostgreSQL + psycopg / psycopg2 | The driver MLflow is most often run with | LGPL-3.0, which does not meet the "permissive enough to redistribute" bar set for notebooks |
| SQLite on one host | No service, one file | One writer at a time: vendored MLflow already serialises SQLite work (`store/db/trace_rollups.py`, `server/jobs/utils.py`). Cloud jobs writing back over the network make that the bottleneck; moving to PostgreSQL later is a migration I have not checked |

SQLAlchemy 2.1.8 and Alembic 1.20.1 are already locked; pg8000 would be the one new
dependency (ask-first).

### Cloud credentials

One set per team, held by the job backend (SkyPilot's own credential configuration). Jobs
carry the submitting member's identity as an MLflow tag for attribution; they do not carry
per-member cloud credentials.

## Fork or depend

Depend on an exact pin until a local change is needed. At the first change, vendor under
`packages/` and update `PROVENANCE.md`, `NOTICE` and `src/quollity/__init__.py` in one commit.
Each new dependency is ask-first under `AGENTS.md`.

| Component | Licence | Start as |
| :--- | :--- | :--- |
| SkyPilot | Apache-2.0 | Pinned dependency (`cloud` backend extra) |
| JupyterHub, JupyterLab, DockerSpawner, OAuthenticator | BSD-3-Clause | Pinned, deployed beside the platform |
| SeaweedFS | Apache-2.0 | Optional deployment, not a dependency |
| MCP servers in §2 | MIT / Apache-2.0 / BSD-3-Clause | Pinned in `.mcp.json` |
| Keycloak | Apache-2.0 | Deployed beside the platform |
| oauth2-proxy | MIT | Deployed in front of the surface and MLflow |
| PostgreSQL | PostgreSQL Licence | Deployed beside the platform |
| pg8000 | BSD-3-Clause | Pinned dependency (team-server extra) |

## Phasing

1. Connections: `connections.yaml`, `quollity connect`, DVC and MLflow wiring, Connections page.
   Built 2026-11-25 (decision 52); see `docs/connections.md`.
2. Team: Keycloak, oauth2-proxy, shared MLflow server on PostgreSQL with workspaces, the
   `authorization_function`, Projects page.
3. Jobs: `local` backend, then `cloud` through SkyPilot; Jobs page. The local backend was built
   2026-11-30 as a host process rather than podman (decision 60); see `docs/jobs.md`.
4. Datasets and Leaderboard pages. Datasets built 2026-11-30 with `quollity data list`; the Leaderboard is
   descoped (decision 63): when it returns, the ranking measure is set by whoever designs the task, and the
   page is a simple report.
5. JupyterHub with shared project mounts; `.mcp.json` with the §2 servers. Notebooks built 2026-12-01
   (decision 66) as one image per checkout, run by `quollity notebook` or the team hub; see
   `docs/notebooks.md`; the surface's Notebooks page links into the hub. `.mcp.json` added 2026-12-01
   (decision 67) with MLflow, filesystem and DuckDB; Jupyter's server waits on `jupyter-collaboration` in the
   image; see `docs/mcp.md`.
6. The platform MCP server, in its own repository, against the functions phases 1–4 add.

## Still open

None from the owner's list. Two things to check when phase 2 starts, not decisions:

1. That MLflow's migrations and auth tables run on PostgreSQL through pg8000.
2. Whether MLflow's auth app accepts the identity oauth2-proxy passes without further
   changes beyond the `authorization_function`. If not, the steps in "If MLflow's auth
   gets in the way" apply.
