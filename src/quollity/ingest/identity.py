"""Identity of a Parquet input: exactly what was read, by the strongest evidence available.

In order of preference (decision 23):

1. `dvc`: the hash in a `.dvc` sidecar on the path or an ancestor, found by `data.resolve`.
   The sidecar is looked up by path alone, so it works in any DVC repo, not only this one.
2. `manifest`: the sha256 of the producer's manifest beside the data or one level up.
   The manifest is trusted as the producer's statement; the data is not re-hashed against it.
3. `content-hash`: a sha256 over the relative path and sha256 of every file read.

An input behind a remote connection (decision 52) skips step 1: there is no sidecar to read.

Like `data.py`, a sidecar or manifest says what the producer pinned, not that the bytes on
disk still match it. `dvc status` in the producing repo answers that.
"""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass
from pathlib import Path

import mlflow
from mlflow.data.dataset_source import DatasetSource
from mlflow.data.meta_dataset import MetaDataset

from quollity import data
from quollity.ingest.reader import MANIFEST_NAMES, ParquetInput
from quollity.provenance import file_sha256


@dataclass(frozen=True)
class IngestIdentity:
    path: str
    kind: str                # "dvc" | "manifest" | "content-hash"
    hash: str                # DVC md5, or "sha256:<hex>" of the manifest or the content
    source: str              # the sidecar or manifest that gave the hash, else "none"
    schema_fingerprint: str
    rows: int
    nfiles: int

    @property
    def name(self) -> str:
        return Path(self.path).name

    def to_tags(self, role: str = "dataset") -> dict[str, str]:
        tags = {
            f"quollity.{role}.path": self.path,
            f"quollity.{role}.hash": self.hash,
            f"quollity.{role}.dvc_file": self.source if self.kind == "dvc" else "none",
            f"quollity.{role}.identity": self.kind,
            f"quollity.{role}.identity_source": self.source,
            f"quollity.{role}.schema": self.schema_fingerprint,
            f"quollity.{role}.rows": str(self.rows),
        }
        if self.kind == "content-hash":
            # Same marker data.py puts on an untracked file, so one search finds both.
            tags[f"quollity.{role}.tracking"] = "none"
        return tags


def _find_manifest(inp: ParquetInput) -> Path | None:
    for d in (inp.base, inp.base.resolve().parent):
        for name in MANIFEST_NAMES:
            m = d / name
            if m.is_file() and m not in inp.files:
                return m
    return None


def _content_hash(inp: ParquetInput) -> str:
    h = hashlib.sha256()
    for f in inp.files:
        h.update(f"{f.relative_to(inp.base).as_posix()}\0{file_sha256(f)}\n".encode())
    return h.hexdigest()


def _remote_sha256(fs, path) -> str:
    h = hashlib.sha256()
    with fs.open(str(path), "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _identify_remote(inp: ParquetInput, common: dict) -> IngestIdentity:
    """A remote connection has no `.dvc` sidecar to read, so: manifest, else content hash.

    The content hash reads every file once more through the same filesystem; for a large
    remote input that is a second download, the price of naming exactly what was read.
    """
    common = {**common, "path": inp.url}
    for d in (inp.base, inp.base.parent):
        for name in MANIFEST_NAMES:
            m = d / name
            if m not in inp.files and inp.fs.isfile(str(m)):
                return IngestIdentity(kind="manifest", hash=f"sha256:{_remote_sha256(inp.fs, m)}", source=str(m), **common)
    h = hashlib.sha256()
    for f in inp.files:
        h.update(f"{f.relative_to(inp.base).as_posix()}\0{_remote_sha256(inp.fs, f)}\n".encode())
    return IngestIdentity(kind="content-hash", hash=f"sha256:{h.hexdigest()}", source="none", **common)


def identify(inp: ParquetInput) -> IngestIdentity:
    if inp.fs is not None:
        return _identify_remote(inp, {"schema_fingerprint": inp.schema_fingerprint(), "rows": inp.count_rows(),
                                      "nfiles": len(inp.files)})
    # A single file is pinned by its own sidecar; a directory or glob by the base's.
    target = inp.files[0] if Path(inp.spec).is_file() else inp.base
    common = {
        "path": data._relative(target),
        "schema_fingerprint": inp.schema_fingerprint(),
        "rows": inp.count_rows(),
        "nfiles": len(inp.files),
    }
    try:
        rev = data.resolve(target.resolve())
        return IngestIdentity(kind="dvc", hash=rev.hash, source=rev.dvc_file, **common)
    except data.NotDvcTracked:
        pass
    if manifest := _find_manifest(inp):
        digest = file_sha256(manifest)
        return IngestIdentity(kind="manifest", hash=f"sha256:{digest}", source=data._relative(manifest), **common)
    return IngestIdentity(kind="content-hash", hash=f"sha256:{_content_hash(inp)}", source="none", **common)


class ParquetDatasetSource(DatasetSource):
    """The MLflow dataset-input record for an ingested Parquet input (cf. DvcDatasetSource)."""

    def __init__(self, identity: IngestIdentity):
        self.identity = identity

    @staticmethod
    def _get_source_type() -> str:
        return "parquet"

    def load(self, **kwargs):  # pragma: no cover - this source only records identity
        raise NotImplementedError("Read with quollity.ingest.reader.open_input")

    @staticmethod
    def _can_resolve(raw_source) -> bool:
        return False

    @classmethod
    def _resolve(cls, raw_source):  # pragma: no cover
        raise NotImplementedError

    def to_dict(self) -> dict:
        return asdict(self.identity)

    @classmethod
    def from_dict(cls, source_dict: dict) -> "ParquetDatasetSource":
        return cls(IngestIdentity(**source_dict))


def log_identity(identity: IngestIdentity, context: str = "ingest", role: str = "dataset") -> None:
    """Record *identity* as an input of the active run plus flat tags, as `data.log_dataset` does."""
    digest = identity.hash.removeprefix("sha256:")[:12]
    dataset = MetaDataset(ParquetDatasetSource(identity), name=identity.name, digest=digest)
    mlflow.log_input(dataset, context=context)
    mlflow.set_tags(identity.to_tags(role))
