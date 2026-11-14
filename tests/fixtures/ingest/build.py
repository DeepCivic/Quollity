"""Rebuild the Parquet fixtures beside this file: `.venv/bin/python -m tests.fixtures.ingest.build`.

Every row is invented. The files are committed so the tests read real Parquet from disk;
this script is the record of how they were made.

No `.dvc` sidecar is kept here: this repo is a DVC repo, and a sidecar under tests/ would
be a tracked output with nothing in the store. The sidecar cases are built in tmp_path.
"""

from __future__ import annotations

import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

HERE = Path(__file__).parent


def main() -> None:
    # Conforms to test.people@1; two Hive partitions, so two files and a `state` column.
    for state, ids, names in (("NSW", [1, 2], ["Ada", "Bo"]), ("ACT", [3], ["Cy"])):
        d = HERE / "people" / f"state={state}"
        d.mkdir(parents=True, exist_ok=True)
        pq.write_table(pa.table({"id": pa.array(ids, pa.int64()), "name": names, "note": ["x"] * len(ids)}), d / "part-0.parquet")
    # Missing the required `name` column.
    pq.write_table(pa.table({"id": pa.array([1], pa.int64())}), HERE / "people_missing_name.parquet")
    # `id` retyped from int64 to string.
    pq.write_table(pa.table({"id": ["1"], "name": ["Ada"]}), HERE / "people_retyped_id.parquet")
    # A producer snapshot: one table and the producer's manifest beside it.
    snap = HERE / "snapshot"
    snap.mkdir(exist_ok=True)
    pq.write_table(pa.table({"id": pa.array([1, 2], pa.int64()), "name": ["Ada", "Bo"]}), snap / "entities.parquet")
    (snap / "manifest.json").write_text(json.dumps({"id": "fixture-snapshot-1", "tables": ["entities"]}, indent=2) + "\n")


if __name__ == "__main__":
    main()
