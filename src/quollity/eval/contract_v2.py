"""Evaluation result contract, version 2 (decision 41): a core any pack can fill, plus facets.

Version 1 is tool-use-shaped: its dimensions, its failure classes and its required `tools`
belong to one pack. Version 2 keeps what every evaluation has (model, dataset, framework,
scorers, samples, aggregates, execution), adds who produced it (pack, adapter), and puts
everything a single pack owns into a named, versioned **facet**. The core stores a facet
and never reads inside it.

Version 2 is written beside version 1, not instead of it (decision 7: a new version, never
an edit). Until version 1 is retired a version 2 record is derived from the version 1
record of the same run by `from_v1`, which reads no clock and no outside state: the same
version 1 record, pack and adapter give the same version 2 record.

The JSON schema in docs/schemas/eval-result-v2.json is generated from this module and a
test fails if the two drift.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from quollity.eval import contract as v1
from quollity.eval.contract import Aggregate, DatasetIdentity, FrameworkIdentity, ModelIdentity

SCHEMA_VERSION = 2
SCHEMA_PATH = "docs/schemas/eval-result-v2.json"
ARTIFACT_PATH = "evaluation/result-v2.json"

# What happened to a sample, in words every pack shares. Why it failed is the pack's to say, in its facet.
Outcome = Literal["pass", "fail", "error", "limit"]


class PackIdentity(BaseModel):
    name: str
    version: str


class AdapterIdentity(BaseModel):
    name: str
    version: str
    engine: str = Field(description="Distribution name of the engine the adapter drives")
    engine_version: str | None = None


class ScorerIdentity(BaseModel):
    name: str
    version: str


class Facet(BaseModel):
    """One pack's part of the record. `data` is the pack's; the core does not look inside."""

    version: str = Field(description="The pack's version of this facet's shape")
    data: dict[str, Any] = Field(default_factory=dict)


class SampleResult(BaseModel):
    sample_id: str
    epoch: int = 1
    scores: dict[str, float | str] = Field(description="Scorer name to value")
    outcome: Outcome
    explanation: str | None = None
    trace_ref: str | None = Field(default=None, description="MLflow trace id or log location")
    tokens: dict[str, int] = Field(default_factory=dict)
    duration_seconds: float | None = None
    error: str | None = None
    facets: dict[str, dict[str, Any]] = Field(default_factory=dict, description="Facet name to this sample's part of it")


class EvalResult(BaseModel):
    schema_version: Literal[2] = SCHEMA_VERSION
    created_at: str
    pack: PackIdentity
    adapter: AdapterIdentity
    model: ModelIdentity
    dataset: DatasetIdentity
    framework: FrameworkIdentity
    scorers: list[ScorerIdentity]
    samples: list[SampleResult]
    aggregates: list[Aggregate]
    execution: dict[str, Any] = Field(default_factory=dict, description="Execution conditions (provenance.capture)")
    facets: dict[str, Facet] = Field(default_factory=dict, description="Facet name to the pack's run-level part")

    @model_validator(mode="after")
    def _sample_facets_are_declared(self) -> EvalResult:
        # A sample facet with no run-level entry has no version, so nobody could say how to read it.
        for s in self.samples:
            stray = set(s.facets) - set(self.facets)
            if stray:
                raise ValueError(f"sample {s.sample_id}: facets {sorted(stray)} are not declared in the result's facets")
        return self

    def outcome_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for s in self.samples:
            counts[s.outcome] = counts.get(s.outcome, 0) + 1
        return counts


def outcome_of(failure: v1.FailureClass) -> Outcome:
    if failure == v1.FailureClass.none:
        return "pass"
    if failure == v1.FailureClass.runtime_error:
        return "error"
    if failure == v1.FailureClass.limit_exceeded:
        return "limit"
    return "fail"


def sample_key(sample_id: str, epoch: int) -> str:
    """How a pack's facet hook addresses one sample of one epoch."""
    return f"{sample_id}/{epoch}"


def from_v1(result: v1.EvalResult, *, pack: Any, adapter: Any, facet: dict[str, Any] | None = None) -> EvalResult:
    """The version 2 record of the run *result* records.

    *pack* and *adapter* are `roles.Pack` and `roles.Adapter`. *facet* is what the pack's `facet` hook returned:
    {"version", "data", "samples": {sample_key: {...}}}, or None for a pack with nothing of its own to say. The
    version 1 fields that only one pack understands (tools, dimension, failure, tool_calls) are dropped here; a
    pack that wants them kept puts them in its facet.
    """
    per_sample = (facet or {}).get("samples") or {}
    samples = [
        SampleResult(
            sample_id=s.sample_id, epoch=s.epoch, scores=s.scores, outcome=outcome_of(s.failure), explanation=s.explanation,
            trace_ref=s.trace_ref, tokens=s.tokens, duration_seconds=s.duration_seconds, error=s.error,
            facets={pack.name: per_sample[sample_key(s.sample_id, s.epoch)]} if sample_key(s.sample_id, s.epoch) in per_sample else {},
        )
        for s in result.samples
    ]
    return EvalResult(
        created_at=result.created_at,
        pack=PackIdentity(name=pack.name, version=pack.version),
        adapter=AdapterIdentity(name=adapter.name, version=adapter.version, engine=adapter.engine, engine_version=result.framework.version),
        model=result.model, dataset=result.dataset, framework=result.framework,
        scorers=[ScorerIdentity(name=s.name, version=s.version) for s in result.scorers],
        samples=samples, aggregates=result.aggregates, execution=result.execution,
        facets={pack.name: Facet(version=str(facet["version"]), data=facet.get("data") or {})} if facet else {},
    )


def json_schema() -> dict[str, Any]:
    return EvalResult.model_json_schema()


def write_schema(path: str | Path = SCHEMA_PATH) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(json_schema(), indent=2, sort_keys=True) + "\n")
    return p


if __name__ == "__main__":
    out = write_schema(sys.argv[1] if len(sys.argv) > 1 else SCHEMA_PATH)
    print(f"wrote {out}")
