"""`quollity data list`: what datasets this project has, where their blobs go, and which runs used them.

Phase 4 of decision 51, the Datasets half (decision 63). One function, `listing`, is what the
CLI prints, what the surface's Datasets page shows and what the platform MCP server's
`data.list_datasets` will call, so the three cannot disagree.

Everything is read, nothing written: the `.dvc` sidecars under `data/`, DVC's default remote
from `.dvc/config`, the ingest contracts, and the MLflow runs tagged with each sidecar's hash.
Whether a dataset's files are in this checkout is reported as present or absent only. Present
is not "matches the sidecar": that needs DVC to hash the files (`dvc status`), which can take
minutes on gigabytes and is not done here.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from quollity.provenance import repo_root

DATA_DIR = "data"
MAX_RUNS = 1000


def default_data_dir() -> Path:
    return (repo_root() or Path.cwd()) / DATA_DIR


def _kind(rel: Path) -> str:
    """The layout folder a sidecar sits in (data/README.md): sft, evalsets, datasets, or other."""
    return rel.parts[0] if len(rel.parts) > 1 and rel.parts[0] in ("sft", "evalsets", "datasets") else "other"


def sidecars(data_dir: Path) -> list[dict[str, Any]]:
    """One row per `.dvc` sidecar under *data_dir*. A sidecar that cannot be read is listed with why."""
    import yaml

    rows = []
    for f in sorted(data_dir.rglob("*.dvc")) if data_dir.is_dir() else []:
        rel = f.relative_to(data_dir)
        if any(p.startswith(".") for p in rel.parts):
            continue
        target = f.with_name(f.name.removesuffix(".dvc"))
        row: dict[str, Any] = {"name": target.name, "kind": _kind(rel), "path": str(rel.with_name(target.name)),
                               "dvc_file": str(rel), "hash": None, "size": None, "nfiles": None,
                               "in_checkout": target.exists(), "error": None}
        try:
            doc = yaml.safe_load(f.read_text()) or {}
            out = (doc.get("outs") or [None])[0]
            if not isinstance(out, dict):
                raise ValueError("no outs")
            row.update(hash=out.get("md5") or out.get("hash"), size=out.get("size"), nfiles=out.get("nfiles"))
            if not row["hash"]:
                raise ValueError("no hash; run `dvc add` again")
        except (yaml.YAMLError, ValueError, AttributeError) as e:
            row["error"] = str(e)
        rows.append(row)
    return rows


def _without_userinfo(url: str) -> str:
    """A remote URL with any `user:password@` dropped. DVC lets a URL carry a password, and this
    listing is shown to every signed-in user of the team server, so it never carries one on."""
    parts = urlsplit(url)
    if "@" not in parts.netloc:
        return url
    return urlunsplit(parts._replace(netloc=parts.netloc.rpartition("@")[2]))


def remote(repo: Path | None) -> dict[str, Any]:
    """DVC's default remote: its name, URL, and whether connections.yaml names it (decision 52)."""
    out: dict[str, Any] = {"name": None, "url": None, "connection": False, "error": None}
    dvc_dir = repo / ".dvc" if repo else None
    if not dvc_dir or not (dvc_dir / "config").is_file():
        out["error"] = "no .dvc/config"
        return out
    try:
        from dvc.config import Config

        cfg = Config(dvc_dir=str(dvc_dir))
        name = cfg["core"].get("remote")
        out["name"] = name
        url = cfg["remote"].get(name, {}).get("url") if name else None
        out["url"] = _without_userinfo(str(url)) if url else None
    except Exception as e:  # noqa: BLE001 - DVC raises its own types for a bad config; the page says why
        out["error"] = f"{type(e).__name__}: {e}"
        return out
    if out["name"]:
        try:
            from quollity import connections

            out["connection"] = out["name"] in connections.load()
        except Exception:  # noqa: BLE001 - a broken connections.yaml is the Connections page's to report
            out["connection"] = False
    return out


def contracts(contracts_dir: Path | None = None) -> list[dict[str, Any]]:
    """The ingest contracts (decision 23), one row each; a malformed one is listed with why, not hidden."""
    from quollity.ingest import contracts as K

    d = Path(contracts_dir or K.CONTRACTS_DIR)
    rows = []
    for p in sorted(d.glob("*@*.yaml")) if d.is_dir() else []:
        try:
            c = K.load(p.stem, d)
            rows.append({"ref": c.ref, "name": c.name, "version": c.version, "producer": c.producer,
                         "producer_schema": c.producer_schema, "keys": list(c.keys), "columns": c.columns, "error": None})
        except K.ContractError as e:
            rows.append({"ref": p.stem, "error": str(e)})
    return rows


def runs_by_hash() -> dict[str, list[dict[str, Any]]]:
    """Dataset hash -> the runs tagged with it (training and evaluation both tag quollity.dataset.hash)."""
    import mlflow
    from mlflow.entities import ViewType

    exps = {e.experiment_id: e.name for e in mlflow.search_experiments(view_type=ViewType.ACTIVE_ONLY)}
    if not exps:
        return {}
    runs = mlflow.search_runs(experiment_ids=list(exps), output_format="list", max_results=MAX_RUNS,
                              filter_string="tags.`quollity.dataset.hash` LIKE '%'", order_by=["attributes.start_time DESC"])
    out: dict[str, list[dict[str, Any]]] = {}
    for r in runs:
        out.setdefault(r.data.tags["quollity.dataset.hash"], []).append(
            {"run_id": r.info.run_id, "name": r.info.run_name, "experiment": exps.get(r.info.experiment_id),
             "start_time": r.info.start_time})
    return out


def listing(data_dir: Path | None = None, *, contracts_dir: Path | None = None, with_runs: bool = True) -> dict[str, Any]:
    """Datasets, the remote their blobs go to, ingest contracts, and the runs that used each dataset.

    *with_runs* False skips MLflow; each dataset's `runs` is then None (not looked up), never [] (none found).
    """
    data_dir = Path(data_dir) if data_dir else default_data_dir()
    rows = sidecars(data_dir)
    used = runs_by_hash() if with_runs else None
    for r in rows:
        r["runs"] = None if used is None else used.get(r["hash"], []) if r["hash"] else []
    return {"data_dir": str(data_dir), "datasets": rows, "remote": remote(repo_root(data_dir)),
            "contracts": contracts(contracts_dir)}


def _list(args: argparse.Namespace) -> int:
    if not args.no_runs:
        from quollity import tracking

        tracking.configure()
    print(json.dumps(listing(Path(args.data_dir) if args.data_dir else None, with_runs=not args.no_runs), indent=2))
    return 0


def register(subparsers: argparse._SubParsersAction, name: str) -> None:
    p = subparsers.add_parser(name, help="list the project's datasets, their DVC remote, ingest contracts and the runs that used them")
    sub = p.add_subparsers(dest="data_command", required=True)
    ls = sub.add_parser("list", help="print the listing as JSON (the same as the surface's Datasets page)")
    ls.add_argument("--data-dir", default=None, help="where the .dvc sidecars live (default: data/ at the repository root)")
    ls.add_argument("--no-runs", action="store_true", help="do not look up runs in MLflow")
    ls.set_defaults(func=_list)
