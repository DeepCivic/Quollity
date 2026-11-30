"""Consumer-side contracts: the columns Quollity relies on in a producer's Parquet output.

A contract is a YAML file named `<name>@<version>.yaml`:

    name: womblex.stat_spans
    version: 1
    producer: womblex
    producer_schema: "3.2"   # optional
    keys: [doc_id, span_id]
    columns:
      doc_id: string
      span_id: int64

Column types are Arrow type strings, compared exactly with `str(field.type)`: `string` is
not `large_string`, and `timestamp[us]` is not `timestamp[ns]`. Extra columns in the data
are allowed. Key columns are declared for the steps that join on them; uniqueness is not
checked here, because that would need a full scan of inputs that can be gigabytes.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pyarrow as pa
import yaml

# The real contracts (step 2) live beside this module, because they state what Quollity needs.
CONTRACTS_DIR = Path(__file__).parent / "contracts"


class ContractError(ValueError):
    """The contract file is missing or malformed."""


@dataclass(frozen=True)
class Contract:
    name: str
    version: int
    producer: str
    keys: tuple[str, ...]
    columns: dict[str, str]  # column -> Arrow type string
    # The producer's own schema version when the contract was written, where it has one.
    # Recorded, not checked: the contract fails on columns, not on a version number.
    producer_schema: str | None = None

    @property
    def ref(self) -> str:
        return f"{self.name}@{self.version}"

    def mismatches(self, schema: pa.Schema) -> list[str]:
        """One message per required column that is missing or retyped; empty when it conforms."""
        out = []
        for column, expected in self.columns.items():
            if column not in schema.names:
                out.append(f"missing required column '{column}' (expected {expected})")
            elif (actual := str(schema.field(column).type)) != expected:
                out.append(f"column '{column}' is {actual}, contract requires {expected}")
        return out


def _parse(path: Path) -> Contract:
    doc = yaml.safe_load(path.read_text()) or {}
    try:
        contract = Contract(
            name=str(doc["name"]),
            version=int(doc["version"]),
            producer=str(doc["producer"]),
            keys=tuple(doc.get("keys") or ()),
            columns={str(k): str(v) for k, v in doc["columns"].items()},
            producer_schema=str(doc["producer_schema"]) if doc.get("producer_schema") else None,
        )
    except (KeyError, AttributeError, TypeError, ValueError) as e:
        raise ContractError(f"{path}: malformed contract ({e!r})") from e
    if path.stem != contract.ref:
        raise ContractError(f"{path}: file name does not match its contents ({contract.ref})")
    if stray := [k for k in contract.keys if k not in contract.columns]:
        raise ContractError(f"{path}: key columns {stray} are not required columns")
    return contract


def load(ref: str, contracts_dir: str | Path | None = None) -> Contract:
    """Load the contract `name@version` from *contracts_dir* (default: this package's)."""
    path = Path(contracts_dir or CONTRACTS_DIR) / f"{ref}.yaml"
    if not path.is_file():
        raise ContractError(f"no contract {ref!r} at {path}")
    return _parse(path)


def load_all(contracts_dir: str | Path | None = None) -> list[Contract]:
    d = Path(contracts_dir or CONTRACTS_DIR)
    return [_parse(p) for p in sorted(d.glob("*@*.yaml"))] if d.is_dir() else []
