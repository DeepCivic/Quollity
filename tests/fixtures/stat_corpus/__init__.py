"""The three-document statistical fixture corpus and the judge for an extractor's spans.

Womblex's `stats` stage and the interim extractor are both judged here (decision 24): each
writes `womblex.stat_spans@1` Parquet over these documents, and `judge` says what it missed
and what it wrongly found. `gold_table` is the smallest output that passes.
"""

from __future__ import annotations

import hashlib
from decimal import Decimal
from pathlib import Path

import pyarrow as pa
import yaml

from quollity.ingest import contracts

HERE = Path(__file__).parent
_ARROW = {"string": pa.string(), "int32": pa.int32(), "bool": pa.bool_(), "float": pa.float32(), "decimal128(38, 4)": pa.decimal128(38, 4)}


def expected() -> list[dict]:
    return yaml.safe_load((HERE / "expected.yaml").read_text())["documents"]


def source_hash(file: str) -> str:
    return hashlib.sha256((HERE / file).read_bytes()).hexdigest()


def gold_table() -> pa.Table:
    """The expected spans as a table that conforms to womblex.stat_spans@1."""
    contract = contracts.load("womblex.stat_spans@1")
    rows = []
    for doc in expected():
        text = (HERE / doc["file"]).read_text()
        for span in doc["spans"]:
            # Each expected text occurs once, so its offset is not a judgement call.
            assert text.count(span["text"]) == 1, (doc["file"], span["text"])
            start = text.index(span["text"])
            rows.append({
                **dict.fromkeys(contract.columns),
                "source_hash": source_hash(doc["file"]), "unit_id": "u0", "feature": span["feature"],
                "elem_order": 0, "char_start": start, "char_end": start + len(span["text"]), "text": span["text"],
                "norm": span.get("norm"), "value": Decimal(span["value"]) if "value" in span else None,
                "inherited": span.get("inherited", False), "ambiguous": False, "vocab_version": "fixture",
            })
    schema = pa.schema([(name, _ARROW[t]) for name, t in contract.columns.items()])
    return pa.Table.from_pylist(rows, schema=schema)


def _matches(row: dict, want: dict) -> bool:
    for field, value in want.items():
        got = row[field]
        if field == "value":
            if got is None or Decimal(got) != Decimal(value):
                return False
        elif got != value:
            return False
    return True


def judge(spans: pa.Table) -> list[str]:
    """Problems with an extractor's output over this corpus; empty means it passes."""
    by_doc: dict[str, list[dict]] = {}
    for row in spans.to_pylist():
        by_doc.setdefault(row["source_hash"], []).append(row)
    problems = []
    for doc in expected():
        rows = by_doc.get(source_hash(doc["file"]), [])
        for want in doc["spans"]:
            if not any(_matches(r, want) for r in rows):
                problems.append(f"{doc['file']}: missing {want}")
        for bad in doc["forbidden"]:
            if any(_matches(r, bad) for r in rows):
                problems.append(f"{doc['file']}: found forbidden {bad}")
    return problems
