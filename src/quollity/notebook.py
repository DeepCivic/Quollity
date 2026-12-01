"""`quollity notebook`: JupyterLab in the project's own environment, in a container (decision 66).

The pattern is Kaggle's and SageMaker Studio's: every notebook starts from one image holding the
environment, datasets are mounted read-only, and work is kept in a folder that outlives the session.
This is the one-person version, on this machine. The team's JupyterHub (deploy/notebooks/) starts
the same image for each signed-in member, with the same layout:

    <repo>                 the repository at its own path, so the SQLite record's absolute
                           artifact paths and the git commit a run records are the same as on the
                           host (the rule decision 64 uses for rented boxes). Read-write here.
    <repo>/notebooks       where JupyterLab opens; notebooks live here
    /quollity/input        <repo>/data, read-only (Kaggle's /kaggle/input)
    ~/.cache/huggingface   the host's model cache, so a model is downloaded once

The image holds only dependencies. PYTHONPATH puts the mounted src/ first, so a change to our code
needs no rebuild; a change to pyproject.toml, uv.lock or packages/ changes the tag and does.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import subprocess
from pathlib import Path
from urllib.parse import quote, urlsplit

from quollity.containers import podman
from quollity.provenance import _git, repo_root

IMAGE = "localhost/quollity-notebook"
CONTAINERFILE = Path("deploy/notebooks/Containerfile")
IGNOREFILE = Path("deploy/notebooks/Containerfile.ignore")
# What goes into the image. packages/ is 400 MB, so it is identified by git's tree id plus any
# uncommitted change under it, rather than by hashing every file.
_HASHED = ("pyproject.toml", "uv.lock", str(CONTAINERFILE), str(IGNOREFILE))
INPUT = "/quollity/input"
NOTEBOOKS = "notebooks"


class NotebookError(RuntimeError):
    pass


def _root() -> Path:
    root = repo_root()
    if root is None:
        raise NotebookError("not inside the repository: run this from the Quollity checkout")
    return root


def image_tag(root: Path) -> str:
    """The image for this checkout: a hash of everything the Containerfile copies except src/."""
    h = hashlib.sha256()
    for rel in _HASHED:
        h.update(rel.encode() + b"\0" + (root / rel).read_bytes() + b"\0")
    h.update((_git(root, "rev-parse", "HEAD:packages") or "").encode())
    h.update((_git(root, "status", "--porcelain", "--", "packages") or "").encode())
    return f"{IMAGE}:{h.hexdigest()[:12]}"


def image_exists(tag: str) -> bool:
    try:
        return subprocess.run([*podman(), "image", "exists", tag]).returncode == 0
    except FileNotFoundError:
        return False


def build(root: Path, tag: str) -> str:
    # flatpak-spawn runs in the caller's cwd, which must exist on the host: use the repository.
    subprocess.run([*podman(), "build", "-t", tag, "-f", str(CONTAINERFILE), "--ignorefile", str(IGNOREFILE), "."],
                   check=True, cwd=root)
    return tag


def hf_cache() -> Path:
    """The host's Hugging Face cache, where `quollity train` and `eval` put models."""
    home = os.environ.get("HF_HOME")
    return Path(home) if home else Path.home() / ".cache" / "huggingface"


def tracking_uri(root: Path) -> str:
    """The record the notebook writes to. Passed explicitly so a kernel in notebooks/ cannot pick
    another one; the repository's own SQLite file unless MLFLOW_TRACKING_URI says otherwise."""
    from quollity.tracking import DEFAULT_DB_NAME

    return os.environ.get("MLFLOW_TRACKING_URI") or f"sqlite:///{root / DEFAULT_DB_NAME}"


def artifact_root_env(root: Path) -> list[str]:
    """Keep a notebook's new experiments' files in <repo>/mlruns, beside the other runs.

    With a SQLite record, MLflow puts a new experiment's artifacts under ./mlruns of the current
    folder, and a kernel's current folder is the notebook's, so they would scatter into notebooks/.
    The vendored MLflow reads its default from _MLFLOW_SERVER_ARTIFACT_ROOT
    (mlflow/tracking/_tracking_service/utils.py, _get_sqlalchemy_store), private but the only
    client-side setting. It also marks the process as a tracking server, which applies the
    server's artifact host policy, so it is set only for the project's own SQLite record, never
    with a tracking server. tests/test_notebook.py checks it inside the image.
    """
    if os.environ.get("MLFLOW_TRACKING_URI"):
        return []
    return ["-e", f"_MLFLOW_SERVER_ARTIFACT_ROOT={root / 'mlruns'}"]


def run_command(root: Path, tag: str, port: int) -> list[str]:
    """The podman command for one person's JupyterLab on this machine's loopback address."""
    root = root.resolve()
    return [
        *podman(), "run", "--rm", "--init", "--pull=never",
        "--name", f"quollity-notebook-{port}",
        # Rootless: root in the container is the owner on the host, so files written in notebooks/
        # belong to them. label=disable for the reason quollity.eval.tools gives: relabelling (:z)
        # would rewrite SELinux contexts on the whole repository.
        "--security-opt", "label=disable",
        # The host's network, so JupyterLab's loopback address is the host's and a tracking server
        # on the host's loopback is reachable. Nothing listens anywhere but 127.0.0.1.
        "--network", "host",
        "-v", f"{root}:{root}",
        "-v", f"{root / 'data'}:{INPUT}:ro",
        "-v", f"{hf_cache()}:/root/.cache/huggingface",
        "-e", f"PYTHONPATH={root / 'src'}",
        "-e", f"MLFLOW_TRACKING_URI={tracking_uri(root)}",
        *artifact_root_env(root),
        "-w", str(root / NOTEBOOKS),
        tag,
        "jupyter", "lab", "--ip=127.0.0.1", f"--port={port}", "--no-browser", "--allow-root",
        f"--ServerApp.root_dir={root / NOTEBOOKS}",
    ]


def hub_url(value: str | None) -> str | None:
    """The team hub's address, as the surface links to it. Only http(s): it becomes an href."""
    if not value:
        return None
    value = value.strip().rstrip("/")
    if urlsplit(value).scheme not in ("http", "https") or not urlsplit(value).netloc:
        raise ValueError(f"the notebooks URL must be http:// or https://, not {value!r}")
    return value


# A runaway folder (a dataset unpacked into notebooks/) must not turn a page load into a disk walk.
_MAX_LISTED = 500


def listing(folder: Path | None = None, hub: str | None = None) -> dict:
    """What the surface's Notebooks page shows: the hub, this checkout's image, and the notebooks
    on this machine's disk. Reads only.

    On a team server that is notebooks/shared and anything committed under notebooks/; a member's
    own folder is their podman volume, mounted only inside their container, so it is not listed.
    A link opens the notebook in the signed-in person's own server (JupyterHub's user-redirect),
    whose root is notebooks/ as here.
    """
    root = repo_root()
    folder = Path(folder) if folder else (root or Path.cwd()) / NOTEBOOKS
    image = None
    if root is not None:
        tag = image_tag(root)
        try:
            built = subprocess.run([*podman(), "image", "exists", tag], capture_output=True, timeout=10).returncode == 0
        except (FileNotFoundError, subprocess.TimeoutExpired):
            built = None  # podman not reachable from here: unknown, not "not built"
        image = {"tag": tag, "built": built}
    found = []
    if folder.is_dir():
        for p in sorted(folder.rglob("*.ipynb")):
            rel = p.relative_to(folder)
            if any(part.startswith(".") for part in rel.parts):  # .ipynb_checkpoints and the like
                continue
            st = p.stat()
            found.append({"path": rel.as_posix(), "size": st.st_size, "modified": int(st.st_mtime * 1000),
                          "url": f"{hub}/hub/user-redirect/lab/tree/{quote(rel.as_posix())}" if hub else None})
            if len(found) > _MAX_LISTED:
                break
    return {"hub": hub, "folder": str(folder), "image": image, "notebooks": found[:_MAX_LISTED],
            "truncated": len(found) > _MAX_LISTED}


def _build(args: argparse.Namespace) -> int:
    root = _root()
    tag = image_tag(root)
    if image_exists(tag) and not args.force:
        print(f"{tag} is already built (--force to rebuild)")
        return 0
    print(build(root, tag))
    return 0


def _run(args: argparse.Namespace) -> int:
    root = _root()
    tag = image_tag(root)
    if not image_exists(tag):
        print(f"{tag} is not built; building it once (several minutes, about 5 GB) ...", flush=True)
        build(root, tag)
    (root / NOTEBOOKS).mkdir(exist_ok=True)
    hf_cache().mkdir(parents=True, exist_ok=True)
    print(f"JupyterLab on http://127.0.0.1:{args.port}/ ; open the link with the token printed below. Ctrl+C stops it.",
          flush=True)
    return subprocess.run(run_command(root, tag, args.port), cwd=root).returncode


def register(subparsers: argparse._SubParsersAction, name: str) -> None:
    p = subparsers.add_parser(name, help="JupyterLab in the project's environment, in a container, on this machine")
    p.add_argument("--port", type=int, default=8888, help="loopback port for JupyterLab (default 8888)")
    p.set_defaults(func=_run)
    sub = p.add_subparsers(dest="notebook_command")
    b = sub.add_parser("build", help="build the notebook image for this checkout (run also builds it when missing)")
    b.add_argument("--force", action="store_true", help="rebuild even if this checkout's image exists")
    b.set_defaults(func=_build)
