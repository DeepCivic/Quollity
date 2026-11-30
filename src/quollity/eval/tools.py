"""Tool environments: the MCP servers an evaluation runs against.

Each server has a spec in tools/mcp/<key>.yaml naming its upstream, an exact pin, and how
to launch it over stdio. `quollity tools fetch` materialises the pin under tools/mcp/bin or
tools/mcp/vendor (gitignored) and, for a spec with a `container` block, builds its image
on the host's podman; `discover` lists the tools the running server advertises, and
`register` stores that tool list in MLflow's MCP registry so the evaluation record can
cite a schema revision (contract field ToolEnvironment).

A container server runs as `podman run -i --rm` per session (decision 20): every
evaluation session starts from fresh server state, and an offline server gets no network.
Live servers call public APIs; nothing here caches or replays their answers.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from quollity.eval.contract import ToolEnvironment
from quollity.provenance import repo_root

SPEC_DIR = Path("tools/mcp")
BIN_DIR = SPEC_DIR / "bin"
VENDOR_DIR = SPEC_DIR / "vendor"
TAG_DIGEST = "quollity.schema_digest"


@dataclass
class ToolServerSpec:
    key: str
    name: str
    version: str
    source: str
    license: str
    network: str
    pin: dict[str, Any]
    command: str = ""
    args: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    cwd: str | None = None
    runtime: dict[str, Any] | None = None
    container: dict[str, Any] | None = None

    @property
    def root(self) -> Path:
        return repo_root() or Path.cwd()

    @property
    def checkout(self) -> Path:
        """Where a git pin is cloned. Specs that share an upstream repo name one checkout."""
        return self.root / VENDOR_DIR / self.pin.get("checkout", self.key)

    @property
    def image(self) -> str:
        """Tag naming the pin and the build recipe, so a changed Containerfile, base digest or
        build argument gets a new image rather than silently reusing the old one."""
        pinned = self.pin.get("commit") or self.pin.get("sha256", "")
        c = self.container or {}
        recipe = {k: c.get(k) for k in ("base", "build_args", "file", "context")}
        if c.get("file"):
            f = Path(self._expand(c["file"]))
            recipe["file_sha256"] = _sha256(f) if f.is_file() else None
        h = hashlib.sha256(json.dumps(recipe, sort_keys=True).encode()).hexdigest()[:8]
        return f"localhost/quollity-mcp-{self.key}:{pinned[:12]}-{h}"

    def _expand(self, value: str) -> str:
        return value.replace("{root}", str(self.root)).replace("{checkout}", str(self.checkout))

    def _podman_run(self) -> list[str]:
        c = self.container or {}
        # label=disable: the mounts are read-only fixtures in the repo, and relabelling them
        # (:z) would rewrite SELinux contexts on the owner's files for a test run.
        cmd = [*podman(), "run", "-i", "--rm", "--pull=never", "--security-opt", "label=disable"]
        if not c.get("network", False):
            cmd += ["--network", "none"]
        for m in c.get("mounts", []):
            cmd += ["-v", f"{self._expand(m['source'])}:{m['target']}:ro"]
        for k, v in self.env.items():
            cmd += ["-e", f"{k}={v}"]
        for secret, var in (c.get("secrets") or {}).items():
            # Held in the host's podman secret store, never in this repo or the record.
            cmd += ["--secret", f"{secret},type=env,target={var}"]
        return cmd + [self.image, *c.get("cmd", [])]

    def resolved_command(self) -> str:
        if self.container:
            return self._podman_run()[0]
        # "python" means this repo's interpreter, so the server sees our pinned packages.
        if self.command == "python":
            return sys.executable
        if self.command == "uv":
            return _uv()
        p = self.root / self.command
        return str(p) if p.exists() else self.command

    def resolved_args(self) -> list[str]:
        if self.container:
            return self._podman_run()[1:]
        # Repo-relative paths in args become absolute so the server runs from anywhere.
        return [str(self.root / a) if a.startswith("tools/") else a for a in self.args]

    def resolved_env(self) -> dict[str, str]:
        if self.container:
            return {}  # passed to the container with -e; the host's podman sees nothing else
        env = {k: str(v) for k, v in self.env.items()}
        if "PYTHONPATH" in env:
            env["PYTHONPATH"] = str(self.root / env["PYTHONPATH"])
        return env

    def launch_record(self) -> dict[str, Any]:
        rec: dict[str, Any] = {"command": self.command, "args": self.args, "pin": self.pin, "network": self.network}
        if self.container:
            rec.update(image=self.image, image_id=image_id(self), env=self.env,
                       container={k: v for k, v in self.container.items() if k != "secrets"},
                       secrets=sorted((self.container.get("secrets") or {}).values()))
        return rec


def podman() -> list[str]:
    """The host's podman. Inside a Flatpak sandbox (VSCodium's terminal) the sandbox's own
    podman cannot start, so the host's is reached through flatpak-spawn. QUOLLITY_PODMAN
    overrides both."""
    if os.environ.get("QUOLLITY_PODMAN"):
        return shlex.split(os.environ["QUOLLITY_PODMAN"])
    if Path("/.flatpak-info").exists():
        return ["flatpak-spawn", "--host", "podman"]
    return ["podman"]


def image_id(spec: ToolServerSpec) -> str | None:
    """The built image's id, the identity of what actually ran. None if not built here."""
    try:
        r = subprocess.run([*podman(), "image", "inspect", "--format", "{{.Id}}", spec.image],
                           capture_output=True, text=True)
    except FileNotFoundError:  # no podman on this machine; the record says so with None
        return None
    if r.returncode != 0:
        return None
    return r.stdout.strip() or None


def build_image(spec: ToolServerSpec) -> str:
    """Build the spec's image on the host from the fetched pin. No-op when it exists.

    The base image is replaced by the digest the spec pins (podman build --from), because
    upstream Containerfiles name a moving tag. Python dependencies inside are resolved by
    the upstream install step, so the image id, not the spec, identifies a build.
    """
    c = spec.container or {}
    if subprocess.run([*podman(), "image", "exists", spec.image]).returncode == 0:
        return spec.image
    context = Path(spec._expand(c["context"]))
    file = Path(spec._expand(c["file"])) if c.get("file") else context / "Dockerfile"
    cmd = [*podman(), "build", "-q", "-t", spec.image, "-f", str(file), "--from", c["base"]]
    for k, v in (c.get("build_args") or {}).items():
        cmd += ["--build-arg", f"{k}={v}"]
    # flatpak-spawn runs in the caller's cwd, which must exist on the host: use the repo.
    subprocess.run(cmd + [str(context)], check=True, cwd=spec.root)
    return spec.image


def load_spec(key: str) -> ToolServerSpec:
    root = repo_root() or Path.cwd()
    path = root / SPEC_DIR / f"{key}.yaml"
    doc = yaml.safe_load(path.read_text())
    return ToolServerSpec(**doc)


def all_keys() -> list[str]:
    root = repo_root() or Path.cwd()
    return sorted(p.stem for p in (root / SPEC_DIR).glob("*.yaml"))


def load_specs(keys: list[str] | None) -> list[ToolServerSpec]:
    return [load_spec(k) for k in (keys or all_keys())]


# --- fetch --------------------------------------------------------------------------------

def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch(spec: ToolServerSpec) -> Path:
    """Materialise the pin, then build the image if the spec has one. Verifies the checksum
    or commit; refuses anything else."""
    target = _fetch_pin(spec)
    if spec.container:
        build_image(spec)
    return target


def _fetch_pin(spec: ToolServerSpec) -> Path:
    pin = spec.pin
    if pin["kind"] == "release-asset":
        dest_dir = spec.root / BIN_DIR / spec.key
        dest_dir.mkdir(parents=True, exist_ok=True)
        archive = dest_dir / Path(pin["url"]).name
        if not archive.exists():
            with urllib.request.urlopen(pin["url"], timeout=120) as r, archive.open("wb") as f:
                shutil.copyfileobj(r, f)
        got = _sha256(archive)
        if got != pin["sha256"]:
            archive.unlink()
            raise RuntimeError(f"{spec.key}: sha256 {got} != pinned {pin['sha256']}; download discarded")
        member = pin["member"]
        with zipfile.ZipFile(archive) as z:
            if member not in z.namelist() or "/" in member:
                raise RuntimeError(f"{spec.key}: {member!r} not a top-level member of the archive")
            target = dest_dir / member
            target.write_bytes(z.read(member))
        target.chmod(0o755)
        return target
    if pin["kind"] == "git":
        dest = spec.checkout
        if not dest.exists():
            subprocess.run(["git", "clone", "-q", spec.source, str(dest)], check=True)
        subprocess.run(["git", "-C", str(dest), "checkout", "-q", pin["commit"]], check=True)
        head = subprocess.run(
            ["git", "-C", str(dest), "rev-parse", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip()
        if head != pin["commit"]:
            raise RuntimeError(f"{spec.key}: checkout is {head}, pin is {pin['commit']}")
        if spec.runtime:
            _build_runtime_env(spec, dest)
        return dest
    raise ValueError(f"{spec.key}: unknown pin kind {pin['kind']!r}")


def _uv() -> str:
    found = shutil.which("uv") or str(Path.home() / ".local" / "bin" / "uv")
    if not Path(found).exists():
        raise FileNotFoundError("uv not found on PATH or in ~/.local/bin")
    return found


def _lock_constraints(lock: Path) -> list[str]:
    """Every name==version in a uv.lock, as pip constraints. Pins transitive packages."""
    import tomllib

    doc = tomllib.loads(lock.read_text())
    return sorted(f"{pkg['name']}=={pkg['version']}" for pkg in doc.get("package", []) if "version" in pkg)


def _build_runtime_env(spec: ToolServerSpec, checkout: Path) -> Path:
    """A separate interpreter for a server whose own packaging cannot be used as-is."""
    rt = spec.runtime or {}
    env_dir = spec.root / rt["env_dir"]
    python = env_dir / "bin" / "python"
    if not python.exists():
        subprocess.run([_uv(), "venv", "-q", "--python", sys.executable, str(env_dir)], check=True)
    cmd = [_uv(), "pip", "install", "-q", "--python", str(python)]
    if "constrain_to_lock" in rt:
        constraints = env_dir / "constraints.txt"
        constraints.write_text("\n".join(_lock_constraints(checkout / rt["constrain_to_lock"])) + "\n")
        cmd += ["-c", str(constraints)]
    subprocess.run(cmd + list(rt["packages"]), check=True)
    return env_dir


# --- discover -----------------------------------------------------------------------------

async def _list_tools(spec: ToolServerSpec) -> list[dict[str, Any]]:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(
        command=spec.resolved_command(),
        args=spec.resolved_args(),
        env={**os.environ, **spec.resolved_env()},
        cwd=spec.cwd,
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.list_tools()
    # Only the parts that define the contract with a model; `meta` and icons are not it.
    keep = ("name", "title", "description", "input_schema", "output_schema", "annotations")
    return [t.model_dump(include=set(keep), mode="json") for t in result.tools]


def discover(spec: ToolServerSpec) -> list[dict[str, Any]]:
    return asyncio.run(_list_tools(spec))


def schema_digest(tools: list[dict[str, Any]]) -> str:
    canon = json.dumps(sorted(tools, key=lambda t: t["name"]), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode()).hexdigest()


# --- register -----------------------------------------------------------------------------

def register(spec: ToolServerSpec, tools: list[dict[str, Any]]) -> tuple[str, str, str]:
    """Store the discovered tool list as `name`/`version` in MLflow's MCP registry.

    A version is a snapshot. If it already exists with the same digest this is a no-op; if
    the live server now advertises different tools, the spec's version must be bumped so
    the change is explicit rather than overwritten.
    """
    from mlflow.entities.mcp_server import MCPTool
    from mlflow.exceptions import MlflowException
    from mlflow.genai import mcp_servers as reg

    digest = schema_digest(tools)
    try:
        existing = reg.get_mcp_server_version(spec.name, spec.version)
    except MlflowException:
        existing = None
    if existing is not None:
        stored = (existing.tags or {}).get(TAG_DIGEST)
        if stored == digest:
            return spec.name, spec.version, digest
        raise RuntimeError(
            f"{spec.key}: {spec.name} {spec.version} is registered with schema digest "
            f"{stored}, live server gives {digest}. Bump `version` in tools/mcp/{spec.key}.yaml."
        )
    reg.register_mcp_server(
        server_json={
            "name": spec.name,
            "version": spec.version,
            "description": f"{spec.key} tool environment (pinned; see tools/mcp/{spec.key}.yaml)",
            "repository": {"url": spec.source, "source": "github"},
        },
        source=spec.source,
        status="active",
        tools=[
            MCPTool(
                name=t["name"],
                title=t.get("title"),
                description=t.get("description"),
                input_schema=t.get("input_schema"),
                output_schema=t.get("output_schema"),
                annotations=t.get("annotations"),
            )
            for t in tools
        ],
    )
    reg.set_mcp_server_version_tag(spec.name, spec.version, TAG_DIGEST, digest)
    for k, v in spec.pin.items():
        reg.set_mcp_server_version_tag(spec.name, spec.version, f"quollity.pin.{k}", str(v))
    reg.set_mcp_server_version_tag(spec.name, spec.version, "quollity.network", spec.network)
    return spec.name, spec.version, digest


def environment(spec: ToolServerSpec, tools: list[dict[str, Any]]) -> ToolEnvironment:
    return ToolEnvironment(
        server=spec.name,
        version=spec.version,
        tools=[t["name"] for t in tools],
        schema_digest=schema_digest(tools),
        launch=spec.launch_record(),
    )


def inspect_server(spec: ToolServerSpec):
    """The Inspect AI handle for this server; tools are fetched when the task runs."""
    from inspect_ai.tool import mcp_server_stdio

    return mcp_server_stdio(
        name=spec.key,
        command=spec.resolved_command(),
        args=spec.resolved_args(),
        env={**os.environ, **spec.resolved_env()},
        cwd=spec.cwd,
    )


# --- cli ----------------------------------------------------------------------------------

def _cmd_fetch(a: argparse.Namespace) -> int:
    for spec in load_specs(a.keys):
        print(f"{spec.key}: {fetch(spec)}")
    return 0


def _cmd_discover(a: argparse.Namespace) -> int:
    for spec in load_specs(a.keys):
        tools = discover(spec)
        print(f"{spec.key}: {spec.name} {spec.version}  digest {schema_digest(tools)[:16]}  {len(tools)} tools")
        if a.write_schemas:
            # The tool definitions a training conversation shows the model (`quollity dataset split --tools-dir`).
            out = Path(a.write_schemas)
            out.mkdir(parents=True, exist_ok=True)
            (out / f"{spec.key}.json").write_text(json.dumps(sorted(tools, key=lambda t: t["name"]), indent=2, sort_keys=True) + "\n")
        for t in tools:
            print(f"  {t['name']}: {(t.get('description') or '').splitlines()[0][:90]}")
    return 0


def _cmd_register(a: argparse.Namespace) -> int:
    from quollity import tracking

    tracking.configure()
    for spec in load_specs(a.keys):
        name, version, digest = register(spec, discover(spec))
        print(f"{spec.key}: registered {name} {version} digest {digest[:16]}")
    return 0


def register_cli(subparsers: argparse._SubParsersAction, name: str) -> None:
    p = subparsers.add_parser(name, help="fetch, discover or register MCP tool environments")
    sub = p.add_subparsers(dest="tools_command", required=True)
    for cmd, fn, help_ in (
        ("fetch", _cmd_fetch, "download or clone each pinned server and verify the pin"),
        ("discover", _cmd_discover, "launch each server over stdio and list its tools"),
        ("register", _cmd_register, "store each server's tool list in MLflow's MCP registry"),
    ):
        q = sub.add_parser(cmd, help=help_)
        q.add_argument("keys", nargs="*", help="server keys (default: all in tools/mcp/)")
        if cmd == "discover":
            q.add_argument("--write-schemas", metavar="DIR", help="also write each server's tool definitions to DIR/<key>.json")
        q.set_defaults(func=fn)



