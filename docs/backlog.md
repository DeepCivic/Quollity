# Remediation backlog

Known risks and gaps that are recorded but not fixed yet. One entry per item; ids (`R1`, `R2`, ...)
are stable and never reused. When an item is fixed, set its status to `done` and name the commit;
don't delete the entry. Why this is a file and not GitHub issues: decision 53.

Status is `open`, `done` or `wontfix` (with a reason).

## R1 `dvc push` / `dvc pull` to an S3 connection is untested

- **From:** phase 1, Connections (decision 52)
- **Gap:** Nothing has pushed to or pulled from an S3 connection through DVC. DVC's S3 plugin
  (dvc-s3) comes only with `uv sync --extra s3` (`s3 = ["dvc[s3]"]` in `pyproject.toml`), which the
  owner put off. Until then a connection can test as reachable on the Connections page while
  `dvc push` stops with "requires 'dvc-s3' to be installed".
- **Where:** `write_dvc_remote()` and `dvc_url()`, [src/quollity/connections.py:289-316](../src/quollity/connections.py#L289-L316);
  CLI `quollity connect dvc NAME` ([connections.py:364-366](../src/quollity/connections.py#L364-L366)).
- **Reproduce:** `uv sync --extra s3`, start SeaweedFS as in [connections.md](connections.md#what-has-been-checked),
  `quollity connect dvc team-s3 --default`, then `dvc push` and `dvc pull` with `AWS_PROFILE` unset.
- **Proposed fix:** with the owner's go-ahead for the extra, run that round trip against SeaweedFS and
  record the result in connections.md. No code change expected.
- **Tried 2026-11-30:** the owner said go ahead with the extra. Not run: the cloud session it was
  tried in has no Docker daemon, and starting the SeaweedFS 4.55 release binary was refused by the
  session's permissions. Still to run on a machine that can start SeaweedFS.
- **Status:** open

## R2 A sub-path can escape a local connection's root folder

- **From:** phase 1, Connections (decision 52)
- **Risk:** `Connection.location()` joins the sub-path onto the root with `base / sub`. An absolute
  sub-path replaces the root, and `..` is not resolved, so `local:/etc/passwd` names `/etc/passwd`
  and `local:../../x` names a folder outside the store. Ingest reads whatever that names.
- **Where:** `Connection.location()`, [src/quollity/connections.py:69-75](../src/quollity/connections.py#L69-L75);
  reached through `split_spec()` ([connections.py:160-172](../src/quollity/connections.py#L160-L172)),
  CLI `quollity connect url` ([connections.py:305-309](../src/quollity/connections.py#L305-L309)) and
  `quollity ingest` ([src/quollity/ingest/reader.py:116-124](../src/quollity/ingest/reader.py#L116-L124)).
- **Reproduce:** a `connections.yaml` with `local: {url: store}`, then
  `quollity connect --file connections.yaml url local:/etc/passwd` prints `/etc/passwd` (run 2026-11-25).
- **Proposed fix:** in `location()`, resolve `base / sub.lstrip("/")` and refuse it with
  `ConnectionsError` unless it is `base` or inside it (`Path.is_relative_to`). For remote kinds,
  refuse `..` segments in the sub-path. Add tests for both.
- **Fixed:** as proposed, except the local check is lexical (`os.path.normpath`) rather than
  `resolve()`, so a store that symlinks to data kept elsewhere still works. An absolute sub-path is
  now taken as relative to the root. `quollity ingest` reports the refusal with exit 2. Tests in
  `tests/test_connections.py` cover escapes refused and ordinary sub-paths still resolving.
- **Status:** done, 6be3f32

## R3 Test has no timeout of its own

- **From:** phase 1, Connections (decision 52)
- **Risk:** an unroutable S3 endpoint takes about 30 seconds to fail, on botocore's default connect
  timeout. The surface's Test button calls it synchronously, so the request (and a worker) is held
  for that long.
- **Where:** `test()`, [src/quollity/connections.py:211-230](../src/quollity/connections.py#L211-L230);
  CLI `quollity connect test` ([connections.py:300-304](../src/quollity/connections.py#L300-L304));
  surface `GET /api/connections/{name}/test`, [src/quollity/surface/api.py:136-144](../src/quollity/surface/api.py#L136-L144).
- **Reproduce:** an S3 connection with `endpoint_url: http://10.255.255.1` (unroutable), then
  `quollity connect test NAME` and time it.
- **Proposed fix:** run the check in a worker thread and give up after a fixed limit (for example 10
  s) with `"reachable": false, "detail": "no answer within 10 s"`; for S3 also pass botocore
  `connect_timeout`/`retries` through `config_kwargs`. Test it with a fake filesystem that sleeps.
- **Fixed:** as proposed, with a daemon thread (an executor's threads are joined at exit, so the CLI
  would still have waited) and `TEST_TIMEOUT_S = 10`. Checked with a fake filesystem that never
  answers. Not reproduced against a real unroutable endpoint: the machine it was fixed on has a
  network proxy that refuses that address at once, before and after the change.
- **Status:** done, d889185

## R4 `--env` accepts an access key ID; Test detail can show the AWS profile name

- **From:** phase 1, Connections (decision 52)
- **Risk:** two leaks of identifying values. (a) `env` is validated only as an upper-case name, so an
  AWS access key ID (`AKIA` then 16 upper-case letters or digits) is accepted as a variable name, written to the
  committed `connections.yaml` and shown on the surface. (b) A failing Test reports the first line of
  the exception, and botocore's `ProfileNotFound` quotes the profile name. This host's
  `AWS_PROFILE` (an SSO profile) has the account ID in its name, so it would appear in CLI output and
  on the Connections page.
- **Where:** (a) `_ENV_NAME`, [src/quollity/connections.py:50](../src/quollity/connections.py#L50), checked at
  [connections.py:123-125](../src/quollity/connections.py#L123-L125); CLI `--env`,
  [connections.py:333](../src/quollity/connections.py#L333). (b) the catch-all in `test()`,
  [connections.py:229-230](../src/quollity/connections.py#L229-L230).
- **Reproduce:** (a) a connection whose `env` lists a 20-character `AKIA...` key ID loads, and `quollity connect list`
  shows it. (b) with a made-up profile,
  `AWS_PROFILE=111122223333_FakeRole AWS_CONFIG_FILE=/dev/null quollity connect test k` printed
  `ProfileNotFound: The config profile (111122223333_FakeRole) could not be found` (run 2026-11-25).
- **Proposed fix:** (a) refuse env names that look like credentials (`^(AKIA|ASIA)[A-Z0-9]{16}$`,
  and any 12-digit run). (b) in `test()`, replace the values of `AWS_PROFILE` and of the
  connection's `profile` option in the detail with `<profile>`, and mask any 12-digit run. Tests for
  both, using made-up values.
- **Fixed:** as proposed. The reproduction in (b) now prints
  `ProfileNotFound: The config profile (<profile>) could not be found` (run 2026-11-29).
- **Status:** done, 6be3f32

## R5 `platform-connections` is not pushed and has no PR

- **From:** phase 1, Connections (decision 52)
- **Gap:** commits c984b05 and 97d76b9 (and this backlog) are on the local branch
  `platform-connections` only.
- **Where:** git, not code.
- **Proposed fix:** the owner says yes, then `git push -u origin platform-connections` and a PR to
  `main`. Pushing is outward-facing, so it waits for the owner.
- **Fixed:** both commits reached `main` in the merge of phases 1 and 2.
- **Status:** done, e20c031

## R6 A run's `user_id` is whatever the client sends

- **From:** phase 2, Team (decisions 54, 55)
- **Gap:** MLflow takes a run's `user_id` from the request and does not replace it with the
  signed-in user, so a script can attribute a run to anyone, and a run created over plain REST
  has none. Projects are attributed, because MLflow records their creator as an ownership grant.
  Attribution is one of the two reasons logins exist (proposal §5).
- **Where:** `_create_run()`, [packages/mlflow/mlflow/server/handlers.py:2013](../packages/mlflow/mlflow/server/handlers.py#L2013)
  (reads `request_message.user_id`); the signed-in name is set by `_before_request` as
  `g.mlflow_authenticated_user`.
- **Reproduce:** sign in through `http://localhost:4180` and `POST /api/2.0/mlflow/runs/create`
  without `user_id`; `runs/get` shows `user_id` empty (run 2026-11-25, docs/team.md).
- **Proposed fix:** step 2 of "If MLflow's auth gets in the way": our own `mlflow.app` entry point
  wrapping MLflow's auth app with a before-request hook that rewrites `user_id` (and the
  `mlflow.user` tag) on run creation to the signed-in user. Owner decision first: it is the first
  use of step 2.
- **Fixed:** the owner chose "the user that triggered it" (2026-11-30). Done inside `quollity.team_auth`'s
  `authorization_function`, not through step 2: see decision 57 for why. Tested through MLflow's own
  `_create_run` handler; not yet against the running stack.
- **Status:** done, e12fbd9

## R7 No health checks in the team compose file

- **From:** phase 2, Team (decision 54)
- **Gap:** on this host every `exec` into a compose-created container is refused by rootless crun
  (`write to /proc/self/oom_score_adj: Permission denied`), so health checks were removed and start
  order relies on `depends_on` plus `restart: on-failure`. Containers made with the podman CLI do
  accept exec. `podman exec ... psql` does not work either.
- **Where:** [deploy/team/compose.yaml:18](../deploy/team/compose.yaml#L18) (the comment); docs/team.md, "Known limits".
- **Reproduce:** `podman compose -f deploy/team/compose.yaml up -d`, then
  `podman exec quollity-team-postgres-1 true`.
- **Proposed fix:** find why API-created containers differ (compare their OCI `config.json` with
  a CLI-created one), or run the stack with `podman kube play`; then restore the health checks.
- **Proposed 2026-11-30, a third option that needs no exec:** one-shot readiness services on the
  host network whose own main process is the probe, so nothing ever execs into a running container.
  `wait-postgres` runs the pinned postgres image with `pg_isready -h 127.0.0.1 -p 5433` in a retry
  loop; `wait-keycloak` runs the pinned Keycloak image's bash against
  `/dev/tcp/127.0.0.1/9180` for `GET /health/ready` (`KC_HEALTH_ENABLED` is already on). Dependents
  use `depends_on: {wait-x: {condition: service_completed_successfully}}` instead of
  `restart: on-failure`. No new image. Unverified: that docker-compose against podman's API honours
  `service_completed_successfully`, and that a probe container is not refused the same way. Needs
  the owner's host to test, since the fault is that host's.
- **Status:** open

## R8 MLflow's Assistant runs tools on the host for direct loopback callers

- **From:** phase 2, Team (decision 54)
- **Risk:** the Assistant runs tools (Bash, file and python tools) on the server host for callers
  it considers local: a loopback address with no forwarding header. Through oauth2-proxy a member is
  not local (403, checked 2026-11-25), but anyone on the server host holding a valid token who calls
  `127.0.0.1:5050` directly is. That matters on a shared host.
- **Where:** `_is_localhost()`, [packages/mlflow/mlflow/server/assistant/api.py:134](../packages/mlflow/mlflow/server/assistant/api.py#L134).
- **Proposed fix:** have `quollity team server` turn the Assistant off for non-admins, or require
  `MLFLOW_ENABLE_ASSISTANT_SANDBOX=true` (needs Docker), once the setting that does it is confirmed
  in the vendored MLflow. Not urgent on a single-user host.
- **Found 2026-11-29:** the vendored MLflow has no setting that turns the Assistant off; its router is
  always mounted (`packages/mlflow/mlflow/server/fastapi_app.py:417`), and with auth on its routes
  only require a signed-in user (`_get_require_authentication_validator`,
  `packages/mlflow/mlflow/server/auth/__init__.py:9638`), not an admin. The sandbox is
  `MLFLOW_ENABLE_ASSISTANT_SANDBOX=true`, which fails a turn at container start if no `docker`
  executable is available. So the choices are: the sandbox (needs Docker, or a `docker` command that
  podman answers, unchecked); admin-only Assistant routes, which needs step 2 (our own `mlflow.app`
  entry point); or leaving it while the host has one user. Owner decision.
- **Status:** open; the owner said to leave it for now (2026-11-30)

## R9 The surface's adjudication and annotation writes are not covered by MLflow permissions

- **From:** phase 2, Team (decision 54)
- **Gap:** verdicts and finalising write case sets on the surface host's disk, and the reviewer's
  name is typed, not taken from the sign-in. Behind oauth2-proxy only signed-in people reach them,
  but any of them can write as any reviewer name. Annotations go to MLflow, so MLflow checks them.
- **Where:** [src/quollity/surface/api.py:128-140](../src/quollity/surface/api.py#L128-L140) (`verdicts`, `finalise`).
- **Proposed fix:** in team mode, take the reviewer from `/api/team`'s user and refuse a body
  `reviewer` that differs; decide with the owner who may finalise a set.
- **Fixed:** in team mode verdicts, finalising and annotations record the signed-in name MLflow returns,
  ignoring a sent one; the pages show "Reviewing as <name>". Who may finalise was left as any
  signed-in member: the owner asked for no permission groups (2026-11-30).
- **Status:** done, 5c7dc08

## R10 Plain HTTP on loopback only; oauth2-proxy cookies not marked secure

- **From:** phase 2, Team (decision 54)
- **Gap:** Keycloak, both proxies, MLflow and the surface bind to 127.0.0.1 over HTTP, with
  `--cookie-secure=false`. That's fine for one machine, but the team can't use it from other
  machines yet.
- **Where:** [deploy/team/compose.yaml:58](../deploy/team/compose.yaml#L58) (`KC_HTTP_ENABLED`),
  [:98](../deploy/team/compose.yaml#L98) and [:129](../deploy/team/compose.yaml#L129) (`--cookie-secure=false`).
- **Proposed fix:** a TLS reverse proxy in front, `KC_HOSTNAME` set to the real https address,
  `--cookie-secure=true`, and the redirect URIs in the realm export updated to match.
- **Fixed:** `deploy/team/compose.tls.yaml` with Caddy and one configurable domain, `QUOLLITY_DOMAIN` (decision
  59). The merged compose config was checked; the stack has not been started this way.
- **Status:** done, 1f68911

## R11 A misspelt Keycloak group creates a workspace

- **From:** phase 2, Team (decision 55)
- **Risk:** any group named `team-<name>` makes a workspace on its first member's sign-in, so a
  typo (`team-dmeo`) creates a stray team, which is never deleted automatically.
- **Where:** `_ensure_workspaces()`, [src/quollity/team_auth.py:112-140](../src/quollity/team_auth.py#L112-L140).
- **Proposed fix:** optionally restrict team groups to a Keycloak parent group (for example
  `/teams/<name>`), and add a command that lists workspaces with no members for an admin to remove.
- **Fixed:** only teams declared with `quollity team server --teams` (or `QUOLLITY_TEAMS`) count; any other
  `team-<name>` group is ignored and logged (decision 58).
- **Status:** done, 00bb616

## R12 No real third-party sign-in provider has been tested

- **From:** phase 2, Team (decision 56)
- **Gap:** the provider-neutral path (generic `oidc` provider, configurable username and groups
  claims) was checked only against the bundled Keycloak realm. Google, Entra ID, GitLab, Dex, and
  GitHub brokered through Keycloak have not been tried; no accounts for them exist on this machine.
- **Where:** `username_from()` and `groups_from()` in [src/quollity/team_auth.py](../src/quollity/team_auth.py);
  the proxies' `--provider`, `--oidc-issuer-url` and `--client-id` in [deploy/team/compose.yaml](../deploy/team/compose.yaml).
- **Proposed fix:** register a client at the provider the team will actually use, set the
  `QUOLLITY_OIDC_*` variables, and rerun the docs/team.md checks. Before relying on Entra ID, check
  whether its ID tokens carry group names or only ids.
- **Status:** open

## R13 The surface tests need the `eval` extra

- **From:** backlog work, 2026-11-29
- **Gap:** `tests/test_surface.py`, `tests/test_surface_team.py` and two tests in
  `tests/test_connections.py` use Starlette's test client, which needs `httpx`. Nothing in the base
  install or the `dev` group brings `httpx`; it arrives only through the `eval` extra (via `groq`). So
  after `make sync`, those tests fail at collection with "The starlette.testclient module requires
  the httpx package".
- **Where:** `[dependency-groups] dev` in [pyproject.toml](../pyproject.toml).
- **Reproduce:** a fresh `uv sync`, then `uv run pytest tests/test_surface.py`.
- **Proposed fix:** declare `httpx==0.28.1` (the version already locked) in the `dev` group. That is
  a dependency change, so it waits for the owner.
- **Fixed:** as proposed, agreed by the owner 2026-11-30. The surface tests still need the `eval` extra for
  their fixtures; see R14.
- **Status:** done, 1d79875

## R14 `quollity` does not start on a base install

- **From:** backlog work, 2026-11-30
- **Gap:** `src/quollity/cli.py` says the base install must work without the `train` or `eval` extras,
  but `_build_parser()` imports every subcommand's module to register it, and one of them imports
  `inspect_ai` at the top (`src/quollity/eval/record.py:17`). So after a plain `uv sync`, every
  `quollity` command fails, including `quollity connect list` and `quollity team server`. The surface tests'
  fixtures (`tests/fixtures/record.py`) need `inspect_ai` for the same reason.
- **Where:** `_build_parser()`, [src/quollity/cli.py](../src/quollity/cli.py); the top-level import in
  [src/quollity/eval/record.py](../src/quollity/eval/record.py).
- **Reproduce:** `uv sync` (no extras), then `uv run quollity connect list`: `ModuleNotFoundError: No
  module named 'inspect_ai'` (run 2026-11-30).
- **Proposed fix:** find which subcommand module imports `quollity.eval.record` at import time and move
  that import into the function that needs it, then add a test that builds the parser with
  `inspect_ai` hidden.
- **Fixed:** as proposed. It was the only one: `quollity.eval.run` imported `record` at the top; the
  import is now inside `evaluate()`. `tests/test_cli.py` builds the parser in a fresh interpreter
  with every package of the `train` and `eval` extras blocked (read from `pyproject.toml`), and
  fails on the old code. `uv run mlops connect list` worked after a plain `uv sync` (run 2026-11-30, before the rename); `quollity --help` did after a plain `uv sync` on 2026-12-01, once ported.
  The surface tests' fixtures still need `inspect_ai`; that part is unchanged.
- **Status:** done, 8f37a37 (ported from baffb8f)

## R15 The Datasets listing shows a DVC remote's URL with any password in it

- **From:** reconciling claude/zealous-heisenberg-1347g9 into main, 2026-12-01
- **Gap:** `quollity.datasets.remote` returned the default remote's URL as DVC stores it. DVC accepts
  a URL with `user:password@` before the host, so `quollity data list` and the Datasets page (decision 63) would
  show the password, on the team server to every signed-in user. The unmerged branch's own Datasets
  page dropped `user:password@`; main's did not.
- **Where:** `remote()`, [src/quollity/datasets.py](../src/quollity/datasets.py).
- **Fixed:** the URL is shown without its userinfo. `tests/test_datasets.py` writes a `.dvc/config`
  with credentials in the URL and reads it back through DVC's parser; it fails on the old code.
- **Status:** done

## R16 Using remote resources, and the platform as a workbench before Kaggle or SageMaker

- **From:** the owner, 2026-11-27, while choosing a GPU design on claude/mlops-next-build-jk207l (its R17);
  carried to main on 2026-12-01 (decision 65)
- **Gap:** not designed yet. Two questions. First, what is ideal for using remote compute: the cloud
  backend through SkyPilot (decision 61) against a rented box run by hand (docs/remote-gpu.md,
  decision 64), where the box is often itself a container and podman inside it is unverified. Second,
  how the platform works as a workbench whose experiments then run on Kaggle or SageMaker: what carries
  over (the config, the dataset by DVC hash, the record), and what each service needs instead.
- **Where:** not in code. Related: [docs/jobs.md](jobs.md), [docs/remote-gpu.md](remote-gpu.md).
- **Proposed fix:** a proposal in the style of docs/proposal-platform-hooks.md, written after reading
  each service's current documentation, before anything is built.
- **Status:** open

## R17 AMD GPUs are not supported

- **From:** reconciling claude/mlops-next-build-jk207l, 2026-12-01 (decision 65)
- **Gap:** only the CPU build of torch (locally) and the CUDA 13.2 build (cloud jobs, rented boxes) are
  installed. The next-build branch had a ROCm 7.14 extra with its device packages pinned, and read the
  machine's GPU from CDI or AMD's devices. It was built for a container-engine job backend that main did
  not take (decision 60), so it was not ported. Never run on a GPU.
- **Where:** the torch swap in `task()`, [src/quollity/jobs/cloud.py](../src/quollity/jobs/cloud.py);
  the branch's `pyproject.toml` at e8bd8a7 for the pins.
- **Proposed fix:** owner decision first: whether AMD hardware is a target at all. If so, a ROCm swap
  beside the CUDA one, keyed on the accelerator SkyPilot is asked for.
- **Status:** open

## R18 A team notebook cannot log runs to MLflow

- **From:** phase 5, Notebooks (decision 66)
- **Gap:** in a member's container the repository is read-only, so runs must go to the team MLflow
  server, which needs the member's sign-in on each request. A person's ID token lasts five minutes and
  nothing passes it into the container.
- **Where:** `c.DockerSpawner.environment`, [deploy/notebooks/jupyterhub_config.py](../deploy/notebooks/jupyterhub_config.py).
- **Proposed fix:** turn on OAuthenticator's `enable_auth_state` (needs `JUPYTERHUB_CRYPT_KEY`) with a
  refresh age under five minutes, grant each server the scope to read its own user's auth state, and add an
  MLflow request header provider that asks the hub for the current ID token, like
  `quollity.jobs.signin` does for cloud jobs. Unverified that the hub refreshes on an API request.
- **Status:** open

## R19 No GPU in a notebook

- **From:** phase 5, Notebooks (decision 66)
- **Gap:** the notebook image has the CPU build of torch, and no GPU is passed into the container.
- **Where:** [deploy/notebooks/Containerfile](../deploy/notebooks/Containerfile), `run_command()` in
  [src/quollity/notebook.py](../src/quollity/notebook.py).
- **Proposed fix:** a CUDA variant of the image using the swap cloud jobs use, and `--device
  nvidia.com/gpu=all` (CDI) when asked. Needs a machine with an NVIDIA GPU to check.
- **Status:** open
