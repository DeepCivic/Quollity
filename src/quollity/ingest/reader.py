"""Open a Parquet input wherever it lives and stream it in record batches.

An input is a file, a directory, a glob or a Hive-partitioned tree, on local disk or behind a
named connection as `<connection>:<path>` (decision 52). The file list is
resolved here, not by pyarrow's directory discovery, so identity hashes exactly the files
that are read and a manifest or sidecar lying beside the data is never parsed as data.
"""

from __future__ import annotations

import glob as globlib
import hashlib
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

import pyarrow as pa
import pyarrow.dataset as ds

# A producer's manifest sits beside its tables and may itself be Parquet (Womblex writes
# manifest.parquet at the run root). It describes the data; it is not part of it.
MANIFEST_NAMES = ("manifest.json", "manifest.yaml", "manifest.yml", "manifest.parquet")
_GLOB_CHARS = "*?["


class NoParquetFound(FileNotFoundError):
    """The path, directory or glob named no Parquet file."""


@dataclass(frozen=True)
class ParquetInput:
    spec: str               # what the caller asked for
    base: Path              # directory that partition paths and identity are relative to
    files: tuple[Path, ...]
    dataset: ds.Dataset
    # Set for a remote connection only: the fsspec filesystem the files live on, and the
    # URL that was read. Local inputs, local connections included, leave both None.
    fs: Any = None
    url: str | None = None

    @property
    def schema(self) -> pa.Schema:
        return self.dataset.schema

    def count_rows(self) -> int:
        # Answered from the Parquet footers; no column data is read.
        return self.dataset.count_rows()

    def schema_fingerprint(self) -> str:
        """sha256 over `name:type` per column in schema order; metadata is ignored."""
        text = "\n".join(f"{f.name}:{f.type}" for f in self.schema)
        return hashlib.sha256(text.encode()).hexdigest()

    def batches(
        self,
        columns: list[str] | None = None,
        filter: ds.Expression | None = None,
        batch_size: int = 65_536,
    ) -> Iterator[pa.RecordBatch]:
        """Stream record batches; *columns* and *filter* are pushed down to the scan."""
        return self.dataset.to_batches(columns=columns, filter=filter, batch_size=batch_size)


def _is_data_file(p: Path, base: Path) -> bool:
    if p.suffix != ".parquet" or p.name in MANIFEST_NAMES:
        return False
    # Hidden and underscore-prefixed entries are writer bookkeeping (_SUCCESS, .dvc/ ...).
    return not any(part.startswith((".", "_")) for part in p.relative_to(base).parts)


def _resolve_files(spec: str) -> tuple[Path, list[Path]]:
    if any(c in spec for c in _GLOB_CHARS):
        # The base is the longest directory prefix with no wildcard in it.
        static: list[str] = []
        for part in Path(spec).parts:
            if any(c in part for c in _GLOB_CHARS):
                break
            static.append(part)
        base = Path(*static) if static else Path(".")
        files = [Path(f) for f in globlib.glob(spec, recursive=True)]
        return base, sorted(f for f in files if f.is_file() and _is_data_file(f, base))
    p = Path(spec)
    if p.is_dir():
        return p, sorted(f for f in p.rglob("*.parquet") if f.is_file() and _is_data_file(f, p))
    if p.is_file():
        return p.parent, [p]
    return p.parent, []


def _resolve_remote(fs, root: str) -> tuple[PurePosixPath, list[PurePosixPath]]:
    """`_resolve_files` over an fsspec filesystem: same base rule, same exclusions."""
    if any(c in root for c in _GLOB_CHARS):
        static = []
        for part in PurePosixPath(root).parts:
            if any(c in part for c in _GLOB_CHARS):
                break
            static.append(part)
        base = PurePosixPath(*static)
        found = [f for f, info in fs.glob(root, detail=True).items() if info.get("type") == "file"]
    elif fs.isdir(root):
        base, found = PurePosixPath(root), fs.find(root)
    elif fs.isfile(root):
        return PurePosixPath(root).parent, [PurePosixPath(root)]
    else:
        return PurePosixPath(root), []
    return base, sorted(f for f in map(PurePosixPath, found) if _is_data_file(f, base))


def open_input(path: str | Path) -> ParquetInput:
    """Open *path* read-only. Hive `key=value` directories below the base become columns."""
    from quollity import connections

    spec = str(path)
    fs = url = None
    if hit := connections.split_spec(spec):
        conn, sub = hit
        if conn.kind == "local":
            # A local connection is only a named path: read it as one, spec included, so a DVC
            # sidecar on it still gives the identity (identify tests the spec for a single file).
            spec = conn.location(sub)
            base, files = _resolve_files(spec)
        else:
            url = conn.location(sub)
            fs, root = conn.filesystem(sub)
            base, files = _resolve_remote(fs, root)
    else:
        base, files = _resolve_files(spec)
    if not files:
        raise NoParquetFound(f"{spec}: no Parquet files found")
    dataset = ds.dataset(
        [str(f) for f in files],
        filesystem=fs,
        format="parquet",
        partitioning=ds.partitioning(flavor="hive"),
        partition_base_dir=str(base),
    )
    return ParquetInput(spec=spec, base=base, files=tuple(files), dataset=dataset, fs=fs, url=url)
