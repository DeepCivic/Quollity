"""Named storage connections (decision 52): one `connections.yaml`, used by DVC, MLflow and ingest.

A connection is a name for an fsspec URL plus the *names* of the environment variables that
hold its credentials. The storage libraries (s3fs, gcsfs, adlfs and DVC's plugins built on
them) read those variables themselves, so nothing here ever holds a secret: the file lists
which variables a store needs, and `test` says which are unset before it tries to connect.

    local:
      url: .dvcstore                  # relative to this file
    team-s3:
      url: s3://bucket/prefix
      options: {endpoint_url: https://s3.example.org}
      env: [AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY]

Options are an allowlist per scheme, so a key or token cannot be written into the file by
mistake: anything not listed is refused.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

import yaml

from quollity.provenance import repo_root

FILENAME = "connections.yaml"
ENV_FILE = "QUOLLITY_CONNECTIONS"  # points at another connections.yaml (tests, a second checkout)

KINDS = {"": "local", "file": "local", "s3": "s3", "gs": "gs", "gcs": "gs", "az": "azure", "abfs": "azure"}

# fsspec option -> (DVC remote key, MLflow server environment variable). Non-secret only.
# The library that reads each is the one named in the URL scheme; MLflow's S3 client is
# boto3, which takes the endpoint and profile from the environment, not from the URL.
OPTIONS: dict[str, dict[str, tuple[str, str | None]]] = {
    "s3": {"endpoint_url": ("endpointurl", "MLFLOW_S3_ENDPOINT_URL"), "profile": ("profile", "AWS_PROFILE")},
    "gs": {"project": ("projectname", None)},
    "azure": {"account_name": ("account_name", None)},
    "local": {},
}
_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")
_ENV_NAME = re.compile(r"^[A-Z_][A-Z0-9_]*$")
# An env entry is a variable's *name*, written to a committed file and shown on the surface, so
# a value that looks like an identifier is refused (R4): an AWS access key ID matches the name
# pattern above, and a 12-digit run is an AWS account ID.
_LOOKS_LIKE_KEY_ID = re.compile(r"^(AKIA|ASIA)[A-Z0-9]{16}$")
_ACCOUNT_ID = re.compile(r"(?<!\d)\d{12}(?!\d)")


class ConnectionsError(ValueError):
    """connections.yaml is missing, malformed, or names something that is not there."""


@dataclass(frozen=True)
class Connection:
    name: str
    url: str                      # as written; a local relative path is resolved against `root`
    root: Path                    # directory holding connections.yaml
    options: dict[str, str] = field(default_factory=dict)
    env: tuple[str, ...] = ()

    @property
    def kind(self) -> str:
        return KINDS[urlsplit(self.url).scheme]

    def location(self, sub: str = "") -> str:
        """The full URL (or absolute local path) for *sub* inside this connection.

        *sub* comes from a user (`<connection>:<path>`), so it may only name something inside
        the connection: an absolute path or a `..` that climbs out is refused (R2), never
        joined. The check is lexical on purpose; resolving symlinks would refuse a store that
        links to data kept elsewhere, and anyone who can plant a symlink in it can already write there.
        """
        if self.kind == "local":
            p = Path(self.url.removeprefix("file://"))
            base = p if p.is_absolute() else (self.root / p).resolve()
            if not sub:
                return str(base)
            target = Path(os.path.normpath(base / sub.lstrip("/")))
            if not target.is_relative_to(base):
                raise ConnectionsError(f"{self.name}: {sub!r} is outside the connection's folder")
            return str(target)
        if not sub:
            return self.url
        if ".." in sub.split("/"):
            raise ConnectionsError(f"{self.name}: {sub!r} climbs out of the connection with '..'")
        return f"{self.url.rstrip('/')}/{sub.lstrip('/')}"

    def missing_env(self) -> list[str]:
        return [v for v in self.env if not os.environ.get(v)]

    def filesystem(self, sub: str = "", **extra):
        """(fsspec filesystem, path within it) for *sub*. Imports the backend only when asked."""
        import fsspec

        return fsspec.core.url_to_fs(self.location(sub), **self.options, **extra)

    def public(self) -> dict:
        """What the surface may show: no option is secret (allowlist), env values are never read out."""
        return {"name": self.name, "kind": self.kind, "url": self.url, "options": dict(self.options),
                "env": [{"name": v, "set": bool(os.environ.get(v))} for v in self.env]}


def _validate(name: str, raw: object, root: Path) -> Connection:
    where = f"{FILENAME}: {name}"
    if not _NAME.match(name):
        raise ConnectionsError(f"{where}: a name is a letter then letters, digits, - or _")
    if not isinstance(raw, dict) or not isinstance(raw.get("url"), str) or not raw["url"]:
        raise ConnectionsError(f"{where}: needs a url")
    unknown = set(raw) - {"url", "options", "env"}
    if unknown:
        raise ConnectionsError(f"{where}: unknown field(s) {sorted(unknown)}")
    parts = urlsplit(raw["url"])
    if parts.scheme not in KINDS:
        raise ConnectionsError(f"{where}: scheme {parts.scheme!r} not supported; use one of {sorted(set(KINDS) - {''})} or a path")
    if parts.username or parts.password:
        raise ConnectionsError(f"{where}: the url carries a user or password; name the environment variables in env instead")
    # A query string is where signed URLs keep their token (Azure SAS `?sig=`, presigned S3), and
    # the url is shown on the surface and recorded in MLflow tags.
    if parts.query or parts.fragment:
        raise ConnectionsError(f"{where}: the url carries a query string, which can hold a token; name the environment variables in env instead")
    kind = KINDS[parts.scheme]
    options = raw.get("options") or {}
    if not isinstance(options, dict):
        raise ConnectionsError(f"{where}: options is a mapping of setting -> value")
    bad = set(options) - set(OPTIONS[kind])
    if bad:
        raise ConnectionsError(f"{where}: option(s) {sorted(bad)} not allowed for {kind}; allowed: {sorted(OPTIONS[kind]) or 'none'}. "
                               "Credentials go in env as variable names, never as values")
    # The allowlist covers option names only; an endpoint URL can still carry user:password@.
    for k, v in options.items():
        p = urlsplit(str(v))
        if p.username or p.password or p.query:
            raise ConnectionsError(f"{where}: option {k} carries a user, password or query string; credentials go in env")
    env = raw.get("env") or []
    if not isinstance(env, list) or not all(isinstance(v, str) and _ENV_NAME.match(v) for v in env):
        raise ConnectionsError(f"{where}: env is a list of environment variable names (e.g. AWS_ACCESS_KEY_ID)")
    for v in env:
        if _LOOKS_LIKE_KEY_ID.match(v) or _ACCOUNT_ID.search(v):
            raise ConnectionsError(f"{where}: an env entry looks like an access key or account ID; list the variable's name, not its value")
    return Connection(name=name, url=raw["url"], root=root, options={k: str(v) for k, v in options.items()}, env=tuple(env))


def path(explicit: str | Path | None = None) -> Path:
    if explicit:
        return Path(explicit)
    if os.environ.get(ENV_FILE):
        return Path(os.environ[ENV_FILE])
    return (repo_root() or Path.cwd()) / FILENAME


def load(file: str | Path | None = None) -> dict[str, Connection]:
    """Every connection in the file; an absent file is no connections, not an error."""
    p = path(file)
    if not p.is_file():
        return {}
    try:
        doc = yaml.safe_load(p.read_text()) or {}
    except yaml.YAMLError as e:
        # One error type for every way the file can be wrong, so callers (the surface) answer 400, not 500.
        raise ConnectionsError(f"{p}: not valid YAML: {str(e).splitlines()[0]}") from e
    if not isinstance(doc, dict):
        raise ConnectionsError(f"{p}: expected a mapping of name -> connection")
    root = p.resolve().parent
    return {str(k): _validate(str(k), v, root) for k, v in doc.items()}


def get(name: str, file: str | Path | None = None) -> Connection:
    conns = load(file)
    if name not in conns:
        raise ConnectionsError(f"no connection named {name!r} in {path(file)}" + (f"; known: {', '.join(conns)}" if conns else ""))
    return conns[name]


def split_spec(spec: str, file: str | Path | None = None) -> tuple[Connection, str] | None:
    """`name:sub/path` -> (connection, "sub/path") when *name* is a declared connection, else None.

    A plain path or a URL is never taken for a connection, so ingest keeps working unchanged
    for anyone without a connections.yaml.
    """
    if "://" in spec or ":" not in spec:
        return None
    name, _, sub = spec.partition(":")
    if not _NAME.match(name):
        return None
    conns = load(file)
    return (conns[name], sub) if name in conns else None


def add(name: str, url: str, options: dict[str, str], env: list[str], file: str | Path | None = None) -> Connection:
    """Append one connection. Appending, not re-dumping, keeps the comments people wrote."""
    p = path(file)
    conn = _validate(name, {"url": url, "options": options, "env": env}, p.resolve().parent)
    if name in load(p):
        raise ConnectionsError(f"{p}: {name!r} already exists; edit the file to change it")
    entry: dict = {"url": url}
    if options:
        entry["options"] = options
    if env:
        entry["env"] = env
    text = p.read_text() if p.is_file() else ""
    sep = "" if not text or text.endswith("\n") else "\n"
    new = text + sep + yaml.safe_dump({name: entry}, sort_keys=False, default_flow_style=False)
    # Appending a block entry is only valid after a block mapping; after a flow mapping or a
    # `...` document end it makes the file unreadable, so check before writing, not after.
    try:
        parsed = yaml.safe_load(new)
    except yaml.YAMLError:
        parsed = None
    if not isinstance(parsed, dict) or name not in parsed:
        raise ConnectionsError(f"{p}: cannot append to this file's layout; add {name!r} by hand")
    p.write_text(new)
    return conn


def _container_exists(fs, root: str) -> bool:
    try:
        fs.info(root.lstrip("/").split("/", 1)[0])
        return True
    except FileNotFoundError:
        return False
    except Exception:  # noqa: BLE001 - credentials scoped to a prefix may be refused the bucket itself;
        return True    # that is not evidence it is missing, so keep the earlier "reachable" answer


def _redact(conn: Connection, detail: str) -> str:
    """Hide the profile name and any account ID a library error quotes (R4).

    An SSO profile name commonly embeds the account ID, and botocore's ProfileNotFound echoes it;
    the detail is printed by the CLI and shown on the Connections page.
    """
    for name in {os.environ.get("AWS_PROFILE"), conn.options.get("profile")} - {None, ""}:
        detail = detail.replace(name, "<profile>")
    return _ACCOUNT_ID.sub("<account>", detail)


# Test answers a button on the surface and a CLI command, so it gives up rather than hold a worker
# for botocore's ~30 s default connect timeout against an unroutable endpoint (R3).
TEST_TIMEOUT_S = 10.0
# Fail fast inside the limit too, so an S3 probe that times out is not left retrying in the background.
_S3_FAST = {"config_kwargs": {"connect_timeout": 5, "read_timeout": 5, "retries": {"max_attempts": 1}}}


def test(conn: Connection, sub: str = "") -> dict:
    """Can this machine reach the store with what is in its environment? Never raises."""
    missing = conn.missing_env()
    if missing:
        return {"reachable": False, "detail": f"environment variable(s) not set: {', '.join(missing)}"}
    result: dict = {}
    # A daemon thread, not an executor: an executor's threads are joined at interpreter exit, so
    # `quollity connect test` would still sit out the full connect timeout before returning.
    probe = threading.Thread(target=lambda: result.update(_probe(conn, sub)), daemon=True)
    probe.start()
    probe.join(TEST_TIMEOUT_S)
    if probe.is_alive():
        return {"reachable": False, "detail": f"no answer within {TEST_TIMEOUT_S:g} s"}
    return result or {"reachable": False, "detail": "the check stopped without an answer"}


def _probe(conn: Connection, sub: str) -> dict:
    try:
        fs, root = conn.filesystem(sub, **(_S3_FAST if conn.kind == "s3" else {}))
        info = fs.info(root)
        return {"reachable": True, "detail": f"{info.get('type', 'found')} at {conn.location(sub)}"}
    except FileNotFoundError:
        # An empty prefix is normal before the first push, but a missing bucket is a typo or the
        # wrong account, and both answer "not found" for the path; only the bucket tells them apart.
        if conn.kind != "local" and not _container_exists(fs, root):
            container = root.lstrip("/").split("/", 1)[0]
            return {"reachable": False, "detail": f"no bucket or container {container!r} at this store"}
        return {"reachable": True, "detail": f"reachable; nothing at {conn.location(sub)} yet"}
    except ImportError as e:
        return {"reachable": False, "detail": f"{e} (install the matching extra: uv sync --extra {conn.kind})"}
    except Exception as e:  # noqa: BLE001 - every failure is an answer here, reported by type
        return {"reachable": False, "detail": _redact(conn, f"{type(e).__name__}: {str(e).splitlines()[0][:300] if str(e) else ''}")}


# --- DVC and MLflow wiring --------------------------------------------------------------

def dvc_url(conn: Connection) -> str:
    if conn.kind == "local":
        if Path(conn.url.removeprefix("file://")).is_absolute():
            return conn.location()
        # Relative in connections.yaml stays relative in .dvc/config, so neither carries this
        # machine's paths. DVC's RelPath (what `dvc remote add` uses) is rewritten against .dvc/
        # on save; a plain string is taken as already relative to .dvc/ and would be wrong.
        from dvc.config_schema import RelPath

        return RelPath(conn.location())
    if conn.kind == "azure":
        return "azure://" + conn.url.split("://", 1)[1]  # DVC's scheme for adlfs
    return conn.url.replace("gcs://", "gs://", 1)


def write_dvc_remote(conn: Connection, *, default: bool, repo: str | Path | None = None) -> str:
    """Make *conn* a DVC remote of the same name in the repo's committed .dvc/config."""
    from dvc.repo import Repo

    r = Repo(str(repo) if repo else None)
    remote = {"url": dvc_url(conn)}
    remote.update({OPTIONS[conn.kind][k][0]: v for k, v in conn.options.items()})
    with r.config.edit("repo") as cfg:
        # Update, not replace: keys set with `dvc remote modify` (anonymous login, ssl, ...) stay.
        cfg["remote"].setdefault(conn.name, {}).update(remote)
        if default:
            cfg["core"]["remote"] = conn.name
    return r.config.load_one("repo")["remote"][conn.name]["url"]  # as DVC resolves it (a relative path comes back absolute)


def mlflow_destination(conn: Connection, sub: str = "") -> tuple[str, dict[str, str]]:
    """(--artifacts-destination, environment) for `mlflow server` storing artefacts in *conn*."""
    env = {var: conn.options[k] for k, (_, var) in OPTIONS[conn.kind].items() if var and k in conn.options}
    if conn.kind != "azure":
        return conn.location(sub).replace("gcs://", "gs://", 1), env
    # MLflow's Azure store takes wasbs://container@account.blob.core.windows.net/path only.
    account = conn.options.get("account_name")
    if not account:
        raise ConnectionsError(f"{conn.name}: MLflow needs options.account_name for an Azure store")
    container, _, rest = conn.location(sub).split("://", 1)[1].partition("/")
    return f"wasbs://{container}@{account}.blob.core.windows.net/{rest}".rstrip("/"), env


# --- `quollity connect` --------------------------------------------------------------------

def _kv(pairs: list[str]) -> dict[str, str]:
    out = {}
    for p in pairs:
        k, sep, v = p.partition("=")
        if not sep:
            raise ConnectionsError(f"--option takes key=value, got {p!r}")
        out[k] = v
    return out


def _run(args: argparse.Namespace) -> int:
    f = args.file
    try:
        if args.connect_command == "list":
            print(json.dumps([c.public() for c in load(f).values()], indent=2))
        elif args.connect_command == "add":
            conn = add(args.name, args.url, _kv(args.option), args.env, f)
            print(f"added {conn.name} ({conn.kind}) to {path(f)}")
            if args.dvc:
                print(f"dvc remote {conn.name} -> {write_dvc_remote(conn, default=args.default)}")
        elif args.connect_command == "test":
            names = [args.name] if args.name else list(load(f))
            results = {n: test(get(n, f)) for n in names}
            print(json.dumps(results, indent=2))
            return 0 if all(r["reachable"] for r in results.values()) else 1
        elif args.connect_command == "url":
            hit = split_spec(args.spec, f)
            if not hit:
                raise ConnectionsError(f"{args.spec!r} is not <connection>:<path> for a known connection")
            print(hit[0].location(hit[1]))
        elif args.connect_command == "dvc":
            conn = get(args.name, f)
            print(f"dvc remote {conn.name} -> {write_dvc_remote(conn, default=args.default)}")
        elif args.connect_command == "mlflow":
            conn, sub = split_spec(args.spec, f) or (get(args.spec, f), "")
            dest, env = mlflow_destination(conn, sub)
            prefix = " ".join(f"{k}={shlex.quote(v)}" for k, v in env.items())
            print(f"{prefix + ' ' if prefix else ''}mlflow server --artifacts-destination {shlex.quote(dest)}")
    except ConnectionsError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return 0


def register(subparsers: argparse._SubParsersAction, name: str) -> None:
    p = subparsers.add_parser(name, help="named storage connections (connections.yaml) for DVC, MLflow and ingest")
    p.add_argument("--file", default=None, help=f"connections file (default: ${ENV_FILE} or {FILENAME} at the repo root)")
    sub = p.add_subparsers(dest="connect_command", required=True)
    sub.add_parser("list", help="print every connection as JSON; credentials shown as set or not, never their values")
    a = sub.add_parser("add", help="append a connection to the file")
    a.add_argument("name")
    a.add_argument("url", help="a path, or s3:// gs:// az:// URL")
    a.add_argument("--option", action="append", default=[], help="non-secret key=value, e.g. endpoint_url=https://...")
    a.add_argument("--env", action="append", default=[], help="name of an environment variable holding a credential")
    a.add_argument("--dvc", action="store_true", help="also make it a DVC remote")
    a.add_argument("--default", action="store_true", help="with --dvc, make it DVC's default remote")
    t = sub.add_parser("test", help="check each connection (or one) is reachable; exit 1 if any is not")
    t.add_argument("name", nargs="?")
    u = sub.add_parser("url", help="print the full location of <connection>:<path>")
    u.add_argument("spec")
    d = sub.add_parser("dvc", help="write the connection as a DVC remote of the same name in .dvc/config")
    d.add_argument("name")
    d.add_argument("--default", action="store_true", help="make it DVC's default remote")
    m = sub.add_parser("mlflow", help="print the `mlflow server` command storing artefacts in <connection>[:<path>]")
    m.add_argument("spec")
    p.set_defaults(func=_run)
