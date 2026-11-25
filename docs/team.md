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

PostgreSQL holds three databases, each with its own login role: `keycloak`, `mlflow` (tracking)
and `mlflow_auth` (MLflow's users and permissions). They are created by
`deploy/team/initdb/10-databases.sh` the first time the volume is initialised.

Keycloak imports `deploy/team/realm/mlops-realm.json` on first start: realm `mlops`, client
`mlops`, groups `team-demo` and `team-demo-admins`, and two test users, `member1` (in
`team-demo`) and `admin1` (in both). The client secret and the passwords are written in the
file as `${VARIABLE}` names, and Keycloak substitutes them from its environment at import.

### Secrets

Every secret is an environment variable. Nothing in the repository holds a value, and
compose stops with an error if one is unset.

| Variable | Used by |
| :--- | :--- |
| `MLOPS_PG_SUPERUSER_PASSWORD` | PostgreSQL's `postgres` superuser |
| `MLOPS_PG_KEYCLOAK_PASSWORD` | the `keycloak` role; Keycloak's database login |
| `MLOPS_PG_MLFLOW_PASSWORD` | the `mlflow` role; MLflow's tracking and auth databases |
| `MLOPS_KC_ADMIN_PASSWORD` | Keycloak's bootstrap admin `kcadmin` (master realm) |
| `MLOPS_OIDC_CLIENT_SECRET` | the `mlops` client in Keycloak and oauth2-proxy |
| `MLOPS_OAUTH2_COOKIE_SECRET` | oauth2-proxy's cookie encryption; 16, 24 or 32 characters |
| `MLOPS_TEST_MEMBER_PASSWORD`, `MLOPS_TEST_ADMIN_PASSWORD` | the test users `member1` and `admin1` |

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

- Everything binds to loopback over plain HTTP, and oauth2-proxy's cookie is not marked
  secure. To serve other machines, put a TLS reverse proxy in front and set
  `--cookie-secure=true`.
- No health checks. On this host, rootless podman refuses every `exec` into a container that
  compose created (`crun: write to /proc/self/oom_score_adj: Permission denied`), and a
  health check is an exec. Containers are started in order and restarted until what they need
  answers. To run `psql`, use a throwaway container on the host network instead of
  `podman exec`.

## Tracking database

MLflow's tracking store uses the `mlflow` database through pg8000 (decision 54):

```
postgresql+pg8000://mlflow:<MLOPS_PG_MLFLOW_PASSWORD>@127.0.0.1:5433/mlflow
```

## What has been checked

On 2026-11-25, against the containers above (proposal, "Still open", item 1):

- `mlflow db upgrade` on the empty `mlflow` database through `postgresql+pg8000` exited 0,
  created 71 tables and left Alembic at head `f4a9b2c7d1e6` (PostgreSQL 18.6, driver `pg8000`).
- MLflow's tracking store on that database created an experiment and a run, logged a metric
  and a parameter, and read both back.
- MLflow's auth store (which needs Flask-WTF) migrated the empty `mlflow_auth` database through
  pg8000 to head `f1a2b3c4d5e6` (version table `alembic_version_auth`) with its 12 tables, then
  created a user, gave it `USE` and then `MANAGE` in workspace `team-demo`, and deleted it.
