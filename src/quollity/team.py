"""`quollity team server`: start the team's MLflow server behind oauth2-proxy (decision 54).

MLflow's auth app reads its database address from an ini file only, and configparser does not
expand environment variables, so the file has to be written at start with the password in it.
It is written to a private runtime directory (mode 0600), never to the repository, and removed
when the server stops. The tracking store's address goes through MLFLOW_BACKEND_STORE_URI rather
than the command line, so the password is not in the process list either.
"""

from __future__ import annotations

import argparse
import os
import re
import signal
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote

PG_PASSWORD_ENV = "QUOLLITY_PG_MLFLOW_PASSWORD"  # pragma: allowlist secret -- the name of an environment variable, not its value
ADMIN_PASSWORD_ENV = "QUOLLITY_MLFLOW_ADMIN_PASSWORD"  # pragma: allowlist secret -- the name of an environment variable, not its value
# Signs MLflow's CSRF tokens; every server process of one deployment needs the same value.
SECRET_KEY_ENV = "QUOLLITY_MLFLOW_SECRET_KEY"  # pragma: allowlist secret -- the name of an environment variable, not its value
TEAMS_ENV = "QUOLLITY_TEAMS"
ADMIN_USERNAME = "mlflow-admin"  # not a Keycloak username; team_auth refuses one that matches

# Every member edits every project (decision 51): resources without an explicit grant get EDIT
# for anyone holding USE in the workspace.
AUTH_INI = """\
[mlflow]
default_permission = EDIT
database_uri = {auth_uri}
admin_username = {admin}
authorization_function = quollity.team_auth:authenticate
grant_default_workspace_access = false
"""


def default_issuer(environ: dict[str, str]) -> str:
    """Which issuer to trust unless told: a set QUOLLITY_OIDC_ISSUER, else the bundled realm behind
    deploy/team/compose.tls.yaml when QUOLLITY_DOMAIN is set (R10), else the bundled realm on loopback."""
    if environ.get("QUOLLITY_OIDC_ISSUER"):
        return environ["QUOLLITY_OIDC_ISSUER"]
    if environ.get("QUOLLITY_DOMAIN"):
        return f"https://{environ['QUOLLITY_DOMAIN']}:9443/realms/quollity"
    return "http://localhost:8180/realms/quollity"


def database_uri(db: str, host: str, port: int, password: str) -> str:
    return f"postgresql+pg8000://mlflow:{quote(password, safe='')}@{host}:{port}/{db}"


def write_auth_ini(directory: Path, auth_uri: str) -> Path:
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix="mlflow-auth-", suffix=".ini", dir=directory)  # 0600
    with os.fdopen(fd, "w") as f:
        f.write(AUTH_INI.format(auth_uri=auth_uri, admin=ADMIN_USERNAME))
    return Path(name)


def server_env(args: argparse.Namespace, ini: Path, environ: dict[str, str]) -> dict[str, str]:
    pw = environ[PG_PASSWORD_ENV]
    env = dict(environ)
    # Nothing on the team server reads AWS; a host profile name would only reach its logs.
    for k in ("AWS_PROFILE", "AWS_DEFAULT_PROFILE"):
        env.pop(k, None)
    env.update({
        "MLFLOW_BACKEND_STORE_URI": database_uri("mlflow", args.pg_host, args.pg_port, pw),
        "MLFLOW_AUTH_CONFIG_PATH": str(ini),
        "MLFLOW_AUTH_ADMIN_PASSWORD": environ[ADMIN_PASSWORD_ENV],
        "MLFLOW_FLASK_SERVER_SECRET_KEY": environ[SECRET_KEY_ENV],
        "QUOLLITY_OIDC_ISSUER": args.issuer,
        "QUOLLITY_OIDC_AUDIENCE": args.audience,
        "QUOLLITY_OIDC_USERNAME_CLAIMS": args.username_claims,
        "QUOLLITY_OIDC_GROUPS_CLAIM": args.groups_claim,
        TEAMS_ENV: ",".join(teams_from(args.teams)),
    })
    return env


def server_command(args: argparse.Namespace) -> list[str]:
    # A team is a workspace (decision 51); the workspace store lives in the tracking database.
    cmd = [str(Path(sys.executable).with_name("mlflow")), "server", "--app-name", "basic-auth",
           "--enable-workspaces", "--host", "127.0.0.1", "--port", str(args.port)]
    if args.artifacts_destination:
        cmd += ["--artifacts-destination", args.artifacts_destination]
    return cmd


_TEAM_NAME = re.compile(r"^[a-z0-9][a-z0-9-]*$")  # what a `team-<name>` group can carry (quollity.team_auth)


def teams_from(value: str) -> list[str]:
    """The declared team names; ValueError names any that no group could match."""
    teams = sorted({t.strip() for t in value.split(",") if t.strip()})
    bad = [t for t in teams if not _TEAM_NAME.match(t) or t.endswith("-admins")]
    if bad:
        raise ValueError(f"not a team name: {', '.join(bad)} (lower-case letters, digits and -, not ending -admins)")
    return teams


def _run(args: argparse.Namespace) -> int:
    missing = [v for v in (PG_PASSWORD_ENV, ADMIN_PASSWORD_ENV, SECRET_KEY_ENV) if not os.environ.get(v)]
    if missing:
        print(f"error: set {', '.join(missing)} (docs/team.md)", file=sys.stderr)
        return 2
    try:
        teams = teams_from(args.teams)
    except ValueError as e:
        print(f"error: --teams: {e}", file=sys.stderr)
        return 2
    if not teams:
        # With none declared every group is refused, so nobody would get a team: say so now, not on sign-in.
        print(f"error: declare the teams with --teams (or {TEAMS_ENV}), e.g. --teams demo,research (docs/team.md)", file=sys.stderr)
        return 2
    run_dir = Path(os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()) / "quollity-team"
    ini = write_auth_ini(run_dir, database_uri("mlflow_auth", args.pg_host, args.pg_port,
                                                os.environ[PG_PASSWORD_ENV]))
    try:
        proc = subprocess.Popen(server_command(args), env=server_env(args, ini, dict(os.environ)))
        # SIGTERM would otherwise end this process without the `finally`, leaving the file holding
        # the database password behind. Pass the signal on and wait for MLflow to exit instead.
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda signum, _frame: proc.send_signal(signum))
        return proc.wait()
    finally:
        ini.unlink(missing_ok=True)


def register(subparsers: argparse._SubParsersAction, name: str) -> None:
    p = subparsers.add_parser(name, help="team MLflow server behind Keycloak and oauth2-proxy (docs/team.md)")
    sub = p.add_subparsers(dest="team_command", required=True)
    s = sub.add_parser("server", help=f"start MLflow on PostgreSQL with team sign-in; needs {PG_PASSWORD_ENV}, {ADMIN_PASSWORD_ENV} and {SECRET_KEY_ENV}")
    s.add_argument("--port", type=int, default=5050, help="loopback port oauth2-proxy forwards to")
    s.add_argument("--pg-host", default="127.0.0.1")
    s.add_argument("--pg-port", type=int, default=5433)
    # Any OpenID Connect provider (decision 56); the defaults are the bundled Keycloak realm.
    s.add_argument("--issuer", default=default_issuer(dict(os.environ)),
                   help="the OpenID Connect issuer whose ID tokens MLflow trusts (default: $QUOLLITY_OIDC_ISSUER, else the "
                        "bundled Keycloak realm, at https://$QUOLLITY_DOMAIN:9443 when that is set)")
    s.add_argument("--audience", default="quollity", help="the token audience: the client id registered at the provider")
    s.add_argument("--username-claims", default="preferred_username,email",
                   help="claims tried in order for the MLflow username")
    s.add_argument("--groups-claim", default="groups", help="the claim listing the person's groups (team-<name>, team-<name>-admins)")
    s.add_argument("--teams", default=os.environ.get(TEAMS_ENV, ""),
                   help=f"comma-separated team names; a team-<name> group not listed is ignored, so a misspelt one creates nothing (default: ${TEAMS_ENV})")
    s.add_argument("--artifacts-destination", default=None,
                   help="where artefacts go; `quollity connect mlflow` prints one for a connection")
    p.set_defaults(func=_run)
