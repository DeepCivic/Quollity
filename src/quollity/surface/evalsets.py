"""Case sets on disk, for the adjudication page. Thin: the logic is quollity.eval.adjudicate."""

from __future__ import annotations

import re
from dataclasses import asdict
from pathlib import Path
from typing import Any

from quollity.eval import adjudicate
from quollity.eval import cases as C
from quollity.provenance import repo_root

DEFAULT_DIR = "data/evalsets"
# A set name is one path component. Anything else could address a file outside the root,
# and this is the one place the surface writes to disk.
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def default_root() -> Path:
    return (repo_root() or Path.cwd()) / DEFAULT_DIR


def resolve(root: Path, name: str) -> Path:
    if not _NAME.match(name):
        raise ValueError(f"not a case set name: {name!r}")
    p = root / name
    if not (p / C.CASES_FILE).is_file():
        raise FileNotFoundError(f"no case set {name!r} under {root}")
    return p


def list_sets(root: Path) -> list[dict[str, Any]]:
    out = []
    for d in sorted(root.iterdir()) if root.is_dir() else []:
        if not (d / C.CASES_FILE).is_file() or not _NAME.match(d.name):
            continue
        try:
            st = adjudicate.status(d).as_dict()
            st["error"] = None
        except ValueError as e:  # an unreadable set is listed, with why, not hidden
            st = {"error": str(e)}
        meta = C.read_meta(d) or {}
        out.append({"name": d.name, "status": st, "generator": meta.get("generator"),
                    "dvc_tracked": d.with_name(d.name + ".dvc").is_file()})
    return out


def get_set(root: Path, name: str, registry: bool = False) -> dict[str, Any]:
    p = resolve(root, name)
    cases = C.load_cases(p)
    return {
        "name": name,
        "meta": C.read_meta(p) or {},
        "status": adjudicate.status(p).as_dict(),
        "cases": [c.model_dump(exclude_none=True) for c in cases],
        "findings": [asdict(f) for f in adjudicate.check(p, registry=registry)],
        "dvc_tracked": p.with_name(name + ".dvc").is_file(),
    }
