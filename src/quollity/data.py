"""Dataset identity for a run: the DVC content hash of what was actually read.

Decision 5: every dataset revision must be identifiable and retrievable. The identity is
the hash in the `.dvc` sidecar that `dvc add` wrote, which is what `dvc pull` retrieves
by. Nothing here talks to a remote; it only reads the sidecar next to the data.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path

import mlflow
import yaml
from mlflow.data.dataset_source import DatasetSource
from mlflow.data.meta_dataset import MetaDataset


class NotDvcTracked(ValueError):
    """The path has no `.dvc` sidecar on it or any parent directory."""


@dataclass(frozen=True)
class DatasetRevision:
    path: str          # what the caller asked for, repo-relative where possible
    dvc_file: str      # the sidecar that pins it
    hash: str          # md5 for a file, "<md5>.dir" for a directory
    size: int | None
    nfiles: int | None
    within: str | None # relative path inside a tracked directory, else None

    @property
    def name(self) -> str:
        return Path(self.dvc_file).name.removesuffix(".dvc")

    def to_tags(self, role: str = "dataset") -> dict[str, str]:
        return {
            f"quollity.{role}.path": self.path,
            f"quollity.{role}.hash": self.hash,
            f"quollity.{role}.dvc_file": self.dvc_file,
        }


def _relative(p: Path) -> str:
    try:
        return str(p.resolve().relative_to(Path.cwd().resolve()))
    except ValueError:
        return str(p)


def resolve(path: str | Path) -> DatasetRevision:
    """Find the `.dvc` sidecar for *path* (itself or an ancestor) and read its hash."""
    target = Path(path)
    candidates = [target, *target.parents]
    for c in candidates:
        sidecar = c.with_name(c.name + ".dvc") if c.name else None
        if sidecar and sidecar.is_file():
            doc = yaml.safe_load(sidecar.read_text()) or {}
            outs = doc.get("outs") or []
            if not outs:
                raise NotDvcTracked(f"{sidecar} has no outs")
            out = outs[0]
            digest = out.get("md5") or out.get("hash")
            if not digest:
                raise NotDvcTracked(f"{sidecar} has no hash; run `dvc add` again")
            within = None if c == target else str(target.relative_to(c))
            return DatasetRevision(
                path=_relative(target),
                dvc_file=_relative(sidecar),
                hash=digest,
                size=out.get("size"),
                nfiles=out.get("nfiles"),
                within=within,
            )
    raise NotDvcTracked(f"{path} is not under a DVC-tracked path (no .dvc sidecar found)")


class DvcDatasetSource(DatasetSource):
    """Where the data came from, in MLflow's dataset-input vocabulary."""

    def __init__(self, revision: DatasetRevision):
        self.revision = revision

    @staticmethod
    def _get_source_type() -> str:
        return "dvc"

    def load(self, **kwargs):  # pragma: no cover - retrieval is `dvc pull`, not this
        raise NotImplementedError("Retrieve with `dvc pull`; this source only records identity")

    @staticmethod
    def _can_resolve(raw_source) -> bool:
        return False

    @classmethod
    def _resolve(cls, raw_source):  # pragma: no cover
        raise NotImplementedError

    def to_dict(self) -> dict:
        return asdict(self.revision)

    @classmethod
    def from_dict(cls, source_dict: dict) -> "DvcDatasetSource":
        return cls(DatasetRevision(**source_dict))


def log_dataset(revision: DatasetRevision, context: str = "training", role: str = "dataset") -> None:
    """Record *revision* as an input of the active run, plus flat tags for searching."""
    dataset = MetaDataset(DvcDatasetSource(revision), name=revision.name, digest=revision.hash[:12])
    mlflow.log_input(dataset, context=context)
    mlflow.set_tags(revision.to_tags(role))


@dataclass(frozen=True)
class UntrackedFile:
    """A file outside DVC, identified by its sha256. Only for fixtures and dry runs."""

    path: str
    sha256: str

    @property
    def name(self) -> str:
        return Path(self.path).name

    def to_tags(self, role: str = "dataset") -> dict[str, str]:
        return {
            f"quollity.{role}.path": self.path,
            f"quollity.{role}.hash": f"sha256:{self.sha256}",
            f"quollity.{role}.dvc_file": "none",
            f"quollity.{role}.tracking": "none",
        }


def resolve_or_hash(path: str | Path, allow_untracked: bool = False) -> DatasetRevision | UntrackedFile:
    """`resolve`, or with *allow_untracked* a content hash for a file DVC does not know.

    The untracked path exists so that fixtures under tests/ can exercise the tooling. A
    real experiment should never set it; the run is tagged quollity.dataset.tracking=none so
    the omission is visible in the record rather than silent.
    """
    try:
        return resolve(path)
    except NotDvcTracked:
        if not allow_untracked:
            raise
    from quollity.provenance import file_sha256

    p = Path(path)
    digest = file_sha256(p)
    if digest is None:
        raise FileNotFoundError(p)
    return UntrackedFile(path=_relative(p), sha256=digest)


def log_dataset_identity(identity: DatasetRevision | UntrackedFile, context: str = "training") -> None:
    if isinstance(identity, DatasetRevision):
        log_dataset(identity, context=context)
    else:
        mlflow.set_tags(identity.to_tags())
