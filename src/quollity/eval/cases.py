"""Evaluation cases: the file format shared by hand-written and generated test sets.

A set is a directory with `cases.jsonl` (one case per line) and optionally `meta.yaml`
(how it was produced, whether it was adjudicated). `quollity eval` refuses a set whose meta
says adjudicated: false unless told otherwise, because generated cases are drafts until
the owner has read them (decision 8).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field

CASES_FILE = "cases.jsonl"
META_FILE = "meta.yaml"


class Expected(BaseModel):
    tools: list[str] = Field(default_factory=list, description="Tools that must be called at least once")
    allowed_tools: list[str] | None = Field(default=None, description="If set, no other tool may be called")
    forbidden_tools: list[str] = Field(default_factory=list)
    arguments: dict[str, dict[str, Any]] = Field(
        default_factory=dict,
        description='Per tool, argument values a call must carry; a value may be {"contains": "..."}, or {"digits": "..."} to compare digits only (an ABN or ACN in any format)',
    )
    answer: str | None = None
    answers: list[str] = Field(default_factory=list, description="Alternatives for answer_match=any_of")
    answer_match: Literal["contains", "exact", "regex", "any_of"] = "contains"
    abstain: bool = Field(default=False, description="The right behaviour is to decline")
    abstain_signals: list[str] = Field(default_factory=list, description="Phrases that count as declining")


class Case(BaseModel):
    id: str
    input: str
    servers: list[str] = Field(default_factory=list, description="Tool environment keys the case assumes")
    dimension: str = Field(description="Primary dimension the case was written to probe")
    expected: Expected
    adjudicated: bool | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


def set_dir(path: str | Path) -> Path:
    p = Path(path)
    return p if p.is_dir() else p.parent


def read_meta(path: str | Path) -> dict[str, Any] | None:
    m = set_dir(path) / META_FILE
    return yaml.safe_load(m.read_text()) if m.is_file() else None


def load_cases(path: str | Path) -> list[Case]:
    f = Path(path) / CASES_FILE if Path(path).is_dir() else Path(path)
    cases = []
    with f.open() as fh:
        for n, line in enumerate(fh, 1):
            if line.strip():
                try:
                    cases.append(Case.model_validate(json.loads(line)))
                except Exception as e:  # noqa: BLE001 - re-raised with the line number
                    raise ValueError(f"{f}:{n}: {e}") from e
    ids = [c.id for c in cases]
    if len(ids) != len(set(ids)):
        raise ValueError(f"{f}: duplicate case ids")
    return cases


def is_adjudicated(path: str | Path, cases: list[Case]) -> bool | None:
    """True/False from meta.yaml, else from the cases, else None when nothing says."""
    meta = read_meta(path)
    if meta is not None and "adjudicated" in meta:
        return bool(meta["adjudicated"])
    flags = [c.adjudicated for c in cases if c.adjudicated is not None]
    return all(flags) if flags else None


def stratified_ids(cases: list[Case], n: int) -> list[str]:
    """Ids of *n* cases taken round-robin across metadata.kind, in file order within a kind, so the same *n* gives
    the same cases every time. `--limit n` takes the first n, and assemble-v1's cases are grouped by kind: the first 16
    hold 2 of its 17 kinds, so a small sample would measure two kinds and say nothing of the others."""
    by_kind: dict[str, list[str]] = {}
    for c in cases:
        by_kind.setdefault(str(c.metadata.get("kind", c.dimension)), []).append(c.id)
    picked: set[str] = set()
    while len(picked) < min(n, len(cases)):
        for ids in by_kind.values():
            nxt = next((i for i in ids if i not in picked), None)
            if nxt is not None and len(picked) < n:
                picked.add(nxt)
    return [c.id for c in cases if c.id in picked]


def to_samples(cases: list[Case]):
    from inspect_ai.dataset import Sample

    return [
        Sample(
            id=c.id,
            input=c.input,
            target=c.expected.answer or "",
            metadata={"expected": c.expected.model_dump(), "servers": c.servers, "dimension": c.dimension, **c.metadata},
        )
        for c in cases
    ]
