"""`quollity ingest inspect | check`: look at a Parquet input and test it against a contract."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict

from quollity.connections import ConnectionsError
from quollity.ingest import contracts
from quollity.ingest.identity import identify
from quollity.ingest.reader import NoParquetFound, open_input

# Exit statuses: 1 is "the data does not conform"; 2 is "the question could not be asked".
MISMATCH, UNUSABLE = 1, 2


def _inspect(args: argparse.Namespace) -> int:
    try:
        inp = open_input(args.path)
        known = contracts.load_all(args.contracts_dir)
    except (NoParquetFound, contracts.ContractError, ConnectionsError) as e:
        print(f"error: {e}", file=sys.stderr)
        return UNUSABLE
    report = {
        "path": inp.spec,
        "files": len(inp.files),
        "rows": inp.count_rows(),
        "schema": {f.name: str(f.type) for f in inp.schema},
        "identity": asdict(identify(inp)),
        "contracts_matched": [c.ref for c in known if not c.mismatches(inp.schema)],
        "contracts_known": len(known),
    }
    print(json.dumps(report, indent=2))
    return 0


def _check(args: argparse.Namespace) -> int:
    try:
        contract = contracts.load(args.contract, args.contracts_dir)
        inp = open_input(args.path)
    except (NoParquetFound, contracts.ContractError, ConnectionsError) as e:
        print(f"error: {e}", file=sys.stderr)
        return UNUSABLE
    problems = contract.mismatches(inp.schema)
    for p in problems:
        print(f"{contract.ref}: {p}", file=sys.stderr)
    if problems:
        return MISMATCH
    print(f"{inp.spec} conforms to {contract.ref} (producer {contract.producer})")
    return 0


def register(subparsers: argparse._SubParsersAction, name: str) -> None:
    p = subparsers.add_parser(name, help="read Parquet inputs: inspect them, check them against a contract")
    sub = p.add_subparsers(dest="ingest_command", required=True)
    for cmd, func, text in (
        ("inspect", _inspect, "print schema, row count, identity and matching contracts as JSON"),
        ("check", _check, "exit 1 if the input does not conform to the contract"),
    ):
        c = sub.add_parser(cmd, help=text)
        c.add_argument("path", help="a Parquet file, a directory, a glob (quote it) or a Hive-partitioned tree")
        c.add_argument("--contracts-dir", default=None, help="where contracts live (default: the quollity.ingest package)")
        if cmd == "check":
            c.add_argument("--contract", required=True, help="name@version")
        c.set_defaults(func=func)
