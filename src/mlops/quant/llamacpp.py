"""The pinned llama.cpp build: fetch, convert, quantise, serve (decision 13).

Everything runs out of tools/llama.cpp/: `bin/` holds the release binaries verified by
checksum, `src/` the source tree at the matching commit (for the converter script), and
`env/` a separate interpreter with the converter's own pinned requirements. Nothing here
is imported by the base install; `mlops quantise` and `mlops serve` call it.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from mlops.provenance import repo_root

SPEC_PATH = Path("tools/llama.cpp/spec.yaml")
BIN_DIR = Path("tools/llama.cpp/bin")
SRC_DIR = Path("tools/llama.cpp/src")


@dataclass
class LlamaCppSpec:
    key: str
    source: str
    license: str
    pin: dict[str, Any]
    converter: dict[str, Any]
    methods: list[str]

    @property
    def root(self) -> Path:
        return repo_root() or Path.cwd()

    @property
    def tag(self) -> str:
        return self.pin["tag"]

    @property
    def commit(self) -> str:
        return self.pin["commit"]

    def binary(self, name: str) -> Path:
        return self.root / BIN_DIR / name

    @property
    def src(self) -> Path:
        return self.root / SRC_DIR

    @property
    def env_python(self) -> Path:
        return self.root / self.converter["env_dir"] / "bin" / "python"

    def record(self) -> dict[str, Any]:
        """What the MLflow record cites: the build and where it came from."""
        return {"runtime": "llama.cpp", "tag": self.tag, "commit": self.commit, "asset_sha256": self.pin["asset"]["sha256"]}


def load_spec(path: str | Path | None = None) -> LlamaCppSpec:
    p = Path(path) if path else (repo_root() or Path.cwd()) / SPEC_PATH
    return LlamaCppSpec(**yaml.safe_load(p.read_text()))


# --- fetch ----------------------------------------------------------------------------------

def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def extract_flat(archive: Path, dest: Path) -> list[Path]:
    """Extract every regular file of the archive into *dest*, dropping the top directory.

    Refuses members that would land outside *dest* (a path with `..` or an absolute path)
    and anything that is not a plain file, so a tampered archive cannot write elsewhere.
    """
    dest.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    with tarfile.open(archive) as tar:
        for m in tar.getmembers():
            if not m.isfile():
                continue
            parts = Path(m.name).parts
            if m.name.startswith("/") or ".." in parts or len(parts) < 2:
                raise RuntimeError(f"{archive.name}: refusing member {m.name!r}")
            target = dest / Path(*parts[1:])
            target.parent.mkdir(parents=True, exist_ok=True)
            src = tar.extractfile(m)
            assert src is not None
            with target.open("wb") as out:
                shutil.copyfileobj(src, out)
            if m.mode & 0o111:
                target.chmod(0o755)
            written.append(target)
    return written


def fetch_binaries(spec: LlamaCppSpec) -> Path:
    """Download the release archive, verify its sha256, extract it. No-op when present."""
    asset = spec.pin["asset"]
    bin_dir = spec.root / BIN_DIR
    if all(spec.binary(b).is_file() for b in asset["binaries"]):
        return bin_dir
    bin_dir.mkdir(parents=True, exist_ok=True)
    archive = bin_dir / Path(asset["url"]).name
    if not archive.exists():
        with urllib.request.urlopen(asset["url"], timeout=300) as r, archive.open("wb") as f:
            shutil.copyfileobj(r, f)
    got = _sha256(archive)
    if got != asset["sha256"]:
        archive.unlink()
        raise RuntimeError(f"llama.cpp: sha256 {got} != pinned {asset['sha256']}; download discarded")
    extract_flat(archive, bin_dir)
    missing = [b for b in asset["binaries"] if not spec.binary(b).is_file()]
    if missing:
        raise RuntimeError(f"llama.cpp: archive did not contain {missing}")
    return bin_dir


def _git(*args: str, cwd: Path) -> str:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


def fetch_source(spec: LlamaCppSpec) -> Path:
    """Shallow checkout of exactly the pinned commit (a tag can move; the commit cannot)."""
    src = spec.src
    if src.is_dir() and (src / ".git").exists():
        if _git("rev-parse", "HEAD", cwd=src) == spec.commit:
            return src
    src.mkdir(parents=True, exist_ok=True)
    if not (src / ".git").exists():
        _git("init", "-q", cwd=src)
        _git("remote", "add", "origin", spec.source, cwd=src)
    _git("fetch", "-q", "--depth", "1", "origin", spec.commit, cwd=src)
    _git("checkout", "-q", "FETCH_HEAD", cwd=src)
    head = _git("rev-parse", "HEAD", cwd=src)
    if head != spec.commit:
        raise RuntimeError(f"llama.cpp: checkout is {head}, pin is {spec.commit}")
    return src


def _uv() -> str:
    found = shutil.which("uv") or str(Path.home() / ".local" / "bin" / "uv")
    if not Path(found).exists():
        raise FileNotFoundError("uv not found on PATH or in ~/.local/bin")
    return found


def build_converter_env(spec: LlamaCppSpec) -> Path:
    """The converter's own interpreter: its requirements file, plus the in-tree gguf-py."""
    python = spec.env_python
    if python.exists():
        return python
    env_dir = python.parent.parent
    subprocess.run([_uv(), "venv", "-q", "--python", sys.executable, str(env_dir)], check=True)
    req = spec.src / spec.converter["requirements"]
    subprocess.run([_uv(), "pip", "install", "-q", "--python", str(python), "-r", str(req)], check=True)
    subprocess.run([_uv(), "pip", "install", "-q", "--python", str(python), str(spec.src / spec.converter["gguf_py"])], check=True)
    return python


def fetch(spec: LlamaCppSpec | None = None) -> LlamaCppSpec:
    spec = spec or load_spec()
    fetch_binaries(spec)
    fetch_source(spec)
    build_converter_env(spec)
    return spec


# --- convert and quantise -------------------------------------------------------------------

def convert(spec: LlamaCppSpec, hf_dir: Path, out_gguf: Path, outtype: str = "f16") -> Path:
    """HF safetensors directory -> one GGUF file, via the pinned converter in its own env."""
    script = spec.src / spec.converter["script"]
    out_gguf.parent.mkdir(parents=True, exist_ok=True)
    # -I: the converter must not pick up modules from the model directory or cwd.
    cmd = [str(spec.env_python), "-I", str(script), str(hf_dir), "--outfile", str(out_gguf), "--outtype", outtype]
    subprocess.run(cmd, check=True)
    return out_gguf


def quantize(spec: LlamaCppSpec, in_gguf: Path, out_gguf: Path, method: str, threads: int | None = None) -> Path:
    cmd = [str(spec.binary("llama-quantize")), str(in_gguf), str(out_gguf), method]
    if threads:
        cmd.append(str(threads))
    subprocess.run(cmd, check=True)
    return out_gguf


def server_command(
    spec: LlamaCppSpec, gguf: Path, *, port: int = 8080, alias: str = "model", ctx_size: int = 4096,
    threads: int | None = None, host: str = "127.0.0.1", extra: list[str] | None = None,
) -> list[str]:
    """llama-server with OpenAI-style tool calling on (--jinja) and no web UI."""
    cmd = [
        str(spec.binary("llama-server")), "--model", str(gguf), "--alias", alias, "--host", host, "--port", str(port),
        "--ctx-size", str(ctx_size), "--jinja", "--no-webui",
    ]
    if threads:
        cmd += ["--threads", str(threads)]
    return cmd + list(extra or [])


def server_env() -> dict[str, str]:
    """PATH with the binaries' directory first, so llama-server finds its shared objects."""
    spec = load_spec()
    env = dict(os.environ)
    env["LD_LIBRARY_PATH"] = str(spec.root / BIN_DIR) + (":" + env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else "")
    return env
