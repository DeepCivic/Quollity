"""`mlops bundle`: a run's evidence as plain files with checksums (decision 42).

The MLflow run stays the record (decision 5). A bundle is a copy of it that can be read,
moved and checked without MLflow: the result contracts, one line per sample, the model's
lineage, every artefact of the run, and a checksum for each file.

    bundle/
      manifest.json      ids, run status and times, schema versions, pack and adapter, our versions
      result-v1.json     the result contract as recorded (and result-v2.json where the run has one)
      samples.jsonl      one sample per line, from the newest contract version present
      lineage.json       the model under test and each parent back to its base
      artifacts/         every artefact of the run, as stored
      checksums.json     sha256 of every file above

Everything in a bundle comes from the run. No clock is read, so exporting the same run
twice gives the same files. `verify` needs only the directory: it recomputes each checksum
and reports what is missing, changed or added.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

BUNDLE_VERSION = 1
MANIFEST, CHECKSUMS, LINEAGE, SAMPLES, ARTIFACTS = "manifest.json", "checksums.json", "lineage.json", "samples.jsonl", "artifacts"
# Contract artefact path on the run -> file name at the top of the bundle, oldest version first.
RESULTS = {"evaluation/result-v1.json": "result-v1.json", "evaluation/result-v2.json": "result-v2.json"}
TAG_KIND, TAG_PARENT = "mlops.lineage.kind", "mlops.lineage.parent"


def _write_json(path: Path, obj: Any) -> None:
    path.write_text(json.dumps(obj, indent=2, sort_keys=True) + "\n")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def checksums(root: Path) -> dict[str, str]:
    """{posix path relative to *root*: sha256} for every file but the checksum file itself."""
    return {
        p.relative_to(root).as_posix(): _sha256(p)
        for p in sorted(root.rglob("*")) if p.is_file() and p.relative_to(root).as_posix() != CHECKSUMS
    }


def lineage(model_id: str | None) -> list[dict[str, Any]]:
    """The model under test first, then each parent. Stops at a model with no parent, or one it has already seen."""
    import mlflow

    chain: list[dict[str, Any]] = []
    seen: set[str] = set()
    while model_id and model_id not in seen:
        seen.add(model_id)
        m = mlflow.get_logged_model(model_id)
        tags = dict(m.tags or {})
        chain.append({"model_id": model_id, "name": m.name, "kind": tags.get(TAG_KIND), "parent": tags.get(TAG_PARENT) or None,
                      "tags": {k: v for k, v in sorted(tags.items()) if k.startswith("mlops.")}})
        model_id = tags.get(TAG_PARENT) or None
    return chain


def export(run_id: str, out: str | Path) -> Path:
    """Write the bundle for *run_id* into *out*, which must not exist or must be empty."""
    import mlflow

    import mlops
    from mlops import tracking

    tracking.configure()
    root = Path(out)
    if root.exists() and any(root.iterdir()):
        raise FileExistsError(f"{root} is not empty; a bundle is written whole, never into existing files")
    root.mkdir(parents=True, exist_ok=True)
    run = mlflow.get_run(run_id)
    tags = {k: v for k, v in sorted(run.data.tags.items()) if k.startswith(("mlops.", "inspect."))}

    mlflow.artifacts.download_artifacts(run_id=run_id, dst_path=str(root / ARTIFACTS))
    (root / ARTIFACTS).mkdir(exist_ok=True)  # a run with no artefacts still has the directory
    present: dict[str, int] = {}
    newest: dict[str, Any] | None = None
    for src, name in RESULTS.items():
        f = root / ARTIFACTS / src
        if f.is_file():
            shutil.copyfile(f, root / name)
            newest = json.loads(f.read_text())
            present[name] = int(newest["schema_version"])
    if newest is None:
        shutil.rmtree(root)
        raise ValueError(f"run {run_id} has no result contract ({', '.join(RESULTS)}); only evaluation runs can be bundled")
    with (root / SAMPLES).open("w") as fh:
        for s in newest["samples"]:
            fh.write(json.dumps(s, sort_keys=True) + "\n")
    _write_json(root / LINEAGE, {"run_id": run_id, "dataset": newest["dataset"], "models": lineage(tags.get("mlops.model_id"))})
    _write_json(root / MANIFEST, {
        "bundle_version": BUNDLE_VERSION,
        "run": {"run_id": run_id, "experiment_id": run.info.experiment_id, "status": run.info.status,
                "start_time_ms": run.info.start_time, "end_time_ms": run.info.end_time},
        "results": present,
        "samples": {"file": SAMPLES, "schema_version": int(newest["schema_version"]), "count": len(newest["samples"])},
        "pack": tags.get("mlops.pack"),
        "adapter": tags.get("mlops.adapter.evaluate"),
        "tags": tags,
        "mlops": {"versions": mlops.versions(), "upstream": mlops.UPSTREAM},
        # Said rather than left out, so an absent directory is not read as "there were no traces".
        "not_exported": ["traces"],
    })
    _write_json(root / CHECKSUMS, checksums(root))
    return root


def verify(bundle: str | Path) -> list[str]:
    """Problems found in *bundle*; an empty list means every file is present and unchanged and none was added."""
    root = Path(bundle)
    f = root / CHECKSUMS
    if not f.is_file():
        return [f"missing: {CHECKSUMS}"]
    stated: dict[str, str] = json.loads(f.read_text())
    problems = []
    for rel in stated:
        # A checksum file is input from outside: a path that leaves the bundle must not be opened.
        if Path(rel).is_absolute() or ".." in Path(rel).parts:
            problems.append(f"unsafe path in {CHECKSUMS}: {rel}")
    if problems:
        return problems
    actual = checksums(root)
    problems += [f"missing: {rel}" for rel in sorted(set(stated) - set(actual))]
    problems += [f"added: {rel}" for rel in sorted(set(actual) - set(stated))]
    problems += [f"changed: {rel}" for rel in sorted(set(stated) & set(actual)) if stated[rel] != actual[rel]]
    for required in (MANIFEST, LINEAGE, SAMPLES):
        if required not in stated:
            problems.append(f"not covered by {CHECKSUMS}: {required}")
    return problems


def _cmd_export(a: argparse.Namespace) -> int:
    root = export(a.run_id, a.out)
    print(f"wrote {root} ({len(checksums(root))} files)")
    return 0


def _cmd_verify(a: argparse.Namespace) -> int:
    problems = verify(a.bundle)
    print("\n".join(problems) if problems else f"ok: {a.bundle}")
    return 1 if problems else 0


def register(subparsers: argparse._SubParsersAction, name: str) -> None:
    p = subparsers.add_parser(name, help="export an evaluation run's evidence as checksummed files, or verify such a bundle")
    sub = p.add_subparsers(dest="bundle_command", required=True)
    q = sub.add_parser("export", help="write the bundle for an evaluation run")
    q.add_argument("run_id")
    q.add_argument("--out", required=True, help="directory to write; must not exist or must be empty")
    q.set_defaults(func=_cmd_export)
    q = sub.add_parser("verify", help="recompute checksums; exit 1 on any missing, changed or added file")
    q.add_argument("bundle")
    q.set_defaults(func=_cmd_verify)
