# Team

Phase 2 of the platform plan (decisions 51 and 54): people sign in with Keycloak, and a team
shares one MLflow server whose permissions follow the team.

## Services

`deploy/team/compose.yaml` runs three containers on podman. Each image is pinned by digest.

| Service | Version | Address (loopback only) | Licence |
| :--- | :--- | :--- | :--- |
| PostgreSQL | 18.6 | `127.0.0.1:5433` | PostgreSQL |
| Keycloak | 26.8.1 | `http://localhost:8180`, management `127.0.0.1:9180` | Apache-2.0 |
| oauth2-proxy (MLflow) | v7.15.6 | `http://localhost:4180` → MLflow on `127.0.0.1:5050` | MIT |
| oauth2-proxy (surface) | v7.15.6 | `http://localhost:4181` → surface on `127.0.0.1:8600` | MIT |

PostgreSQL holds three databases, each with its own login role: `keycloak`, `mlflow` (tracking)
and `mlflow_auth` (MLflow's users and permissions). They are created by
`deploy/team/initdb/10-databases.sh` the first time the volume is initialised.

Keycloak imports `deploy/team/realm/quollity-realm.json` on first start: realm `quollity`, client
`quollity`, groups `team-demo` and `team-demo-admins`, and two test users, `member1` (in
`team-demo`) and `admin1` (in both). The client secret and the passwords are written in the
file as `${VARIABLE}` names, and Keycloak substitutes them from its environment at import.

### Secrets

Every secret is an environment variable. Nothing in the repository holds a value, and
compose stops with an error if one is unset.

| Variable | Used by |
| :--- | :--- |
| `QUOLLITY_PG_SUPERUSER_PASSWORD` | PostgreSQL's `postgres` superuser |
| `QUOLLITY_PG_KEYCLOAK_PASSWORD` | the `keycloak` role; Keycloak's database login |
| `QUOLLITY_PG_MLFLOW_PASSWORD` | the `mlflow` role; MLflow's tracking and auth databases |
| `QUOLLITY_KC_ADMIN_PASSWORD` | Keycloak's bootstrap admin `kcadmin` (master realm) |
| `QUOLLITY_OIDC_CLIENT_SECRET` | the `quollity` client in Keycloak and oauth2-proxy |
| `QUOLLITY_OAUTH2_COOKIE_SECRET` | oauth2-proxy's cookie encryption; 16, 24 or 32 characters |
| `QUOLLITY_TEST_MEMBER_PASSWORD`, `QUOLLITY_TEST_ADMIN_PASSWORD` | the test users `member1` and `admin1` |
| `QUOLLITY_MLFLOW_ADMIN_PASSWORD` | MLflow's own bootstrap admin `mlflow-admin`, created on first start (`quollity team server`) |
| `QUOLLITY_MLFLOW_SECRET_KEY` | signs MLflow's CSRF tokens; the same value for every server process (`quollity team server`) |

Keep them in a file outside the repository, readable only by you, and load it into the shell
that runs compose. For example, from the VSCodium flatpak, where the host podman is reached
with `flatpak-spawn`:

```sh
flatpak-spawn --host sh -c 'set -a; . /path/outside/repo/team.env; set +a;
  podman compose -f deploy/team/compose.yaml up -d'
```

Clear `AWS_PROFILE` in that shell. Nothing here needs it, and it should not end up in a
container's environment or a log.

### Known limits

- Without `compose.tls.yaml`, everything binds to loopback over plain HTTP and oauth2-proxy's
  cookie is not marked secure. See "Serving other machines" below.
- No health checks. On this host, rootless podman refuses every `exec` into a container that
  compose created (`crun: write to /proc/self/oom_score_adj: Permission denied`), and a
  health check is an exec. Containers are started in order and restarted until what they need
  answers. To run `psql`, use a throwaway container on the host network instead of
  `podman exec`.

### Serving other machines

`deploy/team/compose.tls.yaml` puts Caddy (Apache-2.0) in front over HTTPS. Two settings:

| Variable | What it is |
| :--- | :--- |
| `QUOLLITY_DOMAIN` | The name people use, such as `quollity.example.org`. It must resolve to this host, for people and for this host itself |
| `QUOLLITY_TLS` | An email address to get certificates from a public CA (port 443 must then be reachable from the internet), or `internal` for Caddy's own CA |

```sh
podman compose -f deploy/team/compose.yaml -f deploy/team/compose.tls.yaml up -d
QUOLLITY_DOMAIN=quollity.example.org quollity team server --teams demo
```

| Address | Service |
| :--- | :--- |
| `https://<domain>` | the surface |
| `https://<domain>:8443` | MLflow |
| `https://<domain>:9443` | sign-in (Keycloak) |

One domain with a port per service needs one DNS name and no path rewriting. Everything
follows `QUOLLITY_DOMAIN`: Keycloak's hostname (the issuer in every token), both proxies' issuer and
redirect URLs, the realm's redirect URIs, and `quollity team server`'s default `--issuer`. Cookies
are marked secure. Behind Caddy, Keycloak, both proxies and MLflow still bind to 127.0.0.1.

Things to know:

- Rootless podman cannot bind port 443 unless `net.ipv4.ip_unprivileged_port_start` is 443 or
  lower on the host.
- The realm is imported on Keycloak's first start only. An existing realm keeps its
  `localhost` redirect URIs: add the https ones to the `quollity` client in Keycloak's admin
  console.
- With `QUOLLITY_TLS=internal`, browsers, both proxies and `quollity team server` all fetch from
  `https://<domain>:9443` and must trust Caddy's root certificate, which is in the
  `caddy-data` volume under `caddy/pki/authorities/local/root.crt`. Nothing here installs it
  for them.
- **Not run yet.** Written on a machine with no container runtime, and without Caddy, so the
  stack has not been started this way and the Caddyfile has not been validated by Caddy.
  `docker compose config` was used to check that the two files merge into the addresses
  above.

## Tracking database

MLflow's tracking store uses the `mlflow` database through pg8000 (decision 54):

```
postgresql+pg8000://mlflow:<QUOLLITY_PG_MLFLOW_PASSWORD>@127.0.0.1:5433/mlflow
```

## The MLflow server

```sh
quollity team server --teams demo   # MLflow on 127.0.0.1:5050; people use http://localhost:4180
```

It needs `QUOLLITY_PG_MLFLOW_PASSWORD`, `QUOLLITY_MLFLOW_ADMIN_PASSWORD` and `QUOLLITY_MLFLOW_SECRET_KEY`
in its environment, and the team names in `--teams` (or `QUOLLITY_TEAMS`), comma-separated; it
will not start without them. It runs `mlflow server --app-name basic-auth` on PostgreSQL. The tracking
address goes in through `MLFLOW_BACKEND_STORE_URI`, so the password is not on the command
line. MLflow's auth settings must be an ini file, and MLflow does not expand environment
variables in it, so the launcher writes that file with mode 600 to
`$XDG_RUNTIME_DIR/quollity-team/` and deletes it when the server stops. `AWS_PROFILE` is
removed from the server's environment. `--artifacts-destination` takes what
`quollity connect mlflow` prints.

### How a request is signed in

MLflow's auth settings name `quollity.team_auth:authenticate` as the `authorization_function`.
oauth2-proxy signs the person in with Keycloak and forwards their ID token as
`Authorization: Bearer`. The function then:

1. Verifies the token: signature against the realm's published keys, issuer, audience
   `quollity`, expiry (30 s leeway). Anything else gets 401, including a request that bypasses
   the proxy, with or without a made-up `X-Forwarded-User`.
2. Uses `preferred_username` as the MLflow user, and creates that user on first sign-in with a
   random password nobody is told. The name `mlflow-admin` is refused.
3. Sets workspace roles from Keycloak groups. `team-<name>` gives `USE` in workspace
   `<name>`, and `team-<name>-admins` gives `MANAGE`. A direct workspace grant that no group
   backs is removed, so team membership is managed in Keycloak only. A group change takes
   effect on the user's next request.

Keycloak's tokens last 5 minutes, so oauth2-proxy refreshes the session every 4
(`--cookie-refresh=4m`).

### Using another sign-in provider

Nothing between the browser and MLflow is specific to Keycloak (decision 56). oauth2-proxy uses
its generic `oidc` provider, and `quollity.team_auth` trusts one OpenID Connect issuer, found by
discovery. Keycloak is the bundled default. There are two ways to use something else:

| Route | When | What to set |
| :--- | :--- | :--- |
| **Broker through Keycloak** (recommended) | Several providers at once; providers that are not OpenID Connect (GitHub); providers with no groups (Google) | Add each provider under *Identity providers* in the `quollity` realm. Nothing changes here: MLflow still trusts Keycloak, and teams are still Keycloak groups |
| **Point straight at the provider** | One OpenID Connect provider that sends group names, such as Entra ID, Authentik, GitLab or Dex | `QUOLLITY_OIDC_ISSUER`, `QUOLLITY_OIDC_CLIENT_ID` and `QUOLLITY_OIDC_CLIENT_SECRET` for the proxies; `quollity team server --issuer … --audience <client id>` and, if needed, `--username-claims` and `--groups-claim`. Start only `postgres` and the proxies |

What the provider must give, either way:

- **A signed ID token** whose `aud` is the client id. MLflow checks the signature against the
  issuer's published keys.
- **A username.** The first claim present from `--username-claims` (default
  `preferred_username,email`). An `email` with `email_verified: false` is refused.
- **Groups**, for team roles. The `--groups-claim` claim (default `groups`), as a list or a
  space-separated string, holding names like `team-<name>` and `team-<name>-admins`. A provider
  that sends group ids rather than names (Entra ID by default) needs its names-in-token
  setting, or the broker route. Without groups, a person signs in but is in no team.

Changing the username claim changes who MLflow thinks people are. `member1` and
`member1@example.invalid` are different MLflow users, and the first one's project ownership does
not carry over. Choose the claim before the team starts.

### Teams are workspaces

`quollity team server` starts MLflow with `--enable-workspaces`. The workspace store is the
tracking database. Requests choose a workspace with the `X-MLFLOW-WORKSPACE` header, and
MLflow's own pages do this for you. To make a team, add its name to `--teams` (or
`QUOLLITY_TEAMS`) and restart the server, then create the two groups in Keycloak and add people to
them. A `team-<name>` group whose name is not declared is ignored, and the server log says so,
so a misspelt group (`team-dmeo`) creates no workspace and gives nobody anything (backlog R11).
Taking a name off the list removes its members' grants on their next request; the workspace
itself stays.

| Keycloak group | In workspace `<name>` |
| :--- | :--- |
| `team-<name>` | `USE`, plus the `team-members` role: create projects, log runs, edit every project in the team |
| `team-<name>-admins` | `MANAGE`: everything above, plus deleting anyone's project and administering roles and users |

The first person from a team to sign in creates its workspace and its `team-members` role,
which holds `('workspace', '*', USE)` and `('experiment', '*', EDIT)` (decision 55). Leaving
the group removes both grants on that person's next request. Workspaces are never deleted
automatically. Nobody gets anything in the `default` workspace.

`default_permission` in MLflow's auth settings does not give members access to each other's
projects when workspaces are on. A project nobody has a grant on is denied, which is why the
role exists.

MLflow's Assistant runs tools on the server host for callers it considers local. A request
that comes through oauth2-proxy carries `X-Forwarded-For` and is not local. Someone on the
server host who calls `127.0.0.1:5050` directly with a valid token is.

## The surface

```sh
quollity surface --team-server http://127.0.0.1:5050    # on 127.0.0.1:8600; people use http://localhost:4181
```

A second oauth2-proxy (`oauth2-proxy-surface`, `:4181`) signs people in and forwards their ID
token. The surface stores no session. For each request, middleware holds the token and the
chosen team (`X-MLFLOW-WORKSPACE`), and `quollity.surface.forward.ForwardedIdentity`, registered
with MLflow as a request header provider (`pyproject.toml`), adds them to every MLflow call
made while serving it. Every page, old and new, reads and writes as the person signed in.
MLflow, through `quollity.team_auth`, decides what they may do.

The surface refuses to start with `--team-server` if `MLFLOW_TRACKING_TOKEN`,
`MLFLOW_TRACKING_USERNAME` or `MLFLOW_TRACKING_PASSWORD` is set. MLflow sends those after the
forwarded header, so every page would act as that one account.

**Projects** lists the chosen team's projects (MLflow experiments) and creates one. Someone
in more than one team picks which one, and the choice is remembered in their browser and sent
with every call.

Verdicts, finalising and annotations are recorded under the signed-in person's name, the one
MLflow returns for the forwarded token; a name sent in the request is ignored, and the pages
show "Reviewing as <name>" instead of a box to type in (backlog R9). Verdicts and finalising
still write case sets on this machine's disk, so MLflow's permissions do not apply to them:
any signed-in member can make them.

## What has been checked

On 2026-11-25, against the containers above (proposal, "Still open", item 1):

- `mlflow db upgrade` on the empty `mlflow` database through `postgresql+pg8000` exited 0,
  created 71 tables and left Alembic at head `f4a9b2c7d1e6` (PostgreSQL 18.6, driver `pg8000`).
- MLflow's tracking store on that database created an experiment and a run, logged a metric
  and a parameter, and read both back.
- MLflow's auth store (which needs Flask-WTF) migrated the empty `mlflow_auth` database through
  pg8000 to head `f1a2b3c4d5e6` (version table `alembic_version_auth`) with its 12 tables, then
  created a user, gave it `USE` and then `MANAGE` in workspace `team-demo`, and deleted it.

Check (b), whether MLflow accepts the user oauth2-proxy passes with nothing more than the
`authorization_function` (proposal, "Still open", item 2): **yes**, step 1 is enough. On
2026-11-25, signing in through Keycloak's login form at `http://localhost:4180`:

| Request | MLflow answered |
| :--- | :--- |
| `member1`, `GET /api/2.0/mlflow/users/current` | 200, user `member1`, `is_admin: false`, `is_basic_auth: false` |
| `member1`, `GET /api/3.0/mlflow/users/current/permissions` | `USE` on workspace `demo` |
| `admin1`, the same | user `admin1`, `MANAGE` on workspace `demo` |
| straight to `127.0.0.1:5050` with no token | 401 |
| straight to MLflow with `X-Forwarded-User: admin1` | 401 |
| straight to MLflow with an unsigned (`alg: none`) token naming `admin1` | 401 |
| wrong password at Keycloak | stays on Keycloak's login form |
| `member1` through the proxy, an Assistant route that runs tools | 403, "only accessible from the same host" |

`tests/test_team_auth.py` covers the token checks (expired, wrong audience, wrong issuer, wrong
key, no expiry, `alg: none`, no username, the reserved admin name), the group mapping, the user
sync and the launcher, without Keycloak.

Workspaces, end to end on 2026-11-25. `member1` and `admin1` signed in through Keycloak and
oauth2-proxy, working in workspace `demo`, which was created by the first sign-in:

| Request | Result |
| :--- | :--- |
| `member1` lists workspaces | only `demo` |
| `admin1` creates a project, then `member1` creates one | 200, 200 |
| `member1` logs a run in `admin1`'s project | 200 (before the `team-members` role: 403) |
| `member1` renames `admin1`'s project | 200 |
| `member1` deletes `admin1`'s project | 403 |
| `member1` creates a role in `demo` | 403 |
| `admin1` creates a role in `demo` | 200 |
| `admin1` logs a run in and deletes `member1`'s project | 200, 200 |
| `member1` searches the `default` workspace | 200, no projects |

That table was run before runs were attributed. Since 2026-11-30 (backlog R6) a run's
`user_id` and its `mlflow.user` tag are set to the signed-in user, whatever the client sends,
by `quollity.team_auth` before MLflow's handler reads the request. A run created over REST without
a `user_id` gets one the same way. Checked against MLflow's own run-creation handler in
`tests/test_team_auth.py`, not yet against the running stack. Projects are attributed because
MLflow records their creator as an ownership grant.

The surface, end to end on 2026-11-25, signing in through Keycloak at `http://localhost:4181`:

| Request | Result |
| :--- | :--- |
| `member1`, `GET /api/team` | `user: member1`, `workspaces: [demo]` |
| `member1` creates a project in `demo` | 201 |
| `member1` lists `demo`'s projects | the new project and the team's others |
| `member1` lists projects in `default` | none |
| `member1`, the Runs page's API in `demo` | the team's runs |
| `admin1`, `GET /api/team` | `user: admin1`, `workspaces: [demo]` |
| straight to the surface on `127.0.0.1:8600` with no token: team, list, create | 401 from MLflow, passed through |

`tests/test_surface_team.py` checks that each request's token reaches the MLflow calls made
while serving that request and no other, that only a bearer token is passed on, and that
MLflow's 403 stays a 403.

Any provider, on 2026-11-25, after switching both proxies from `keycloak-oidc` to the generic
`oidc` provider (still pointed at the bundled realm):

- The sign-in and workspace checks above gave the same results: `member1` USE and `admin1`
  MANAGE in `demo`, every bypass 401, members denied deleting projects and creating roles (403),
  and the admin allowed both.
- With `quollity team server --username-claims email`, the same Keycloak users came through as
  `member1@example.invalid` and `admin1@example.invalid`. The admin had `MANAGE` and the
  `team-members` role in `demo`.

Not checked: a real third-party provider (Google, Entra ID, GitHub through brokering, Dex).
No accounts for any exist on this machine.
