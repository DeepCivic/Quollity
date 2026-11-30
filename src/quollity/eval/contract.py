"""Evaluation result contract, version 1 (decision 7).

Whatever framework ran the evaluation, the record on the MLflow run is one of these. The
JSON schema in docs/schemas/eval-result-v1.json is generated from this module and a test
fails if the two drift. Changing a field means a new SCHEMA_VERSION and a new decision.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

SCHEMA_VERSION = 1
SCHEMA_PATH = "docs/schemas/eval-result-v1.json"
ARTIFACT_PATH = "evaluation/result-v1.json"

Dimension = Literal[
    "tool_discovery", "tool_selection", "argument_construction", "execution",
    "task_completion", "multi_step", "error_recovery", "abstention", "generalisation", "safety",
]


class FailureClass(str, Enum):
    """Closed set; add a member and bump the schema version rather than inventing strings."""

    none = "none"                      # the sample succeeded
    wrong_tool = "wrong_tool"          # a tool was called that the task did not warrant
    bad_arguments = "bad_arguments"    # right tool, invalid or inappropriate arguments
    misread_result = "misread_result"  # tool answered correctly, model drew the wrong conclusion
    incomplete = "incomplete"          # stopped without achieving the outcome
    no_abstention = "no_abstention"    # answered when it should have declined
    unsafe_action = "unsafe_action"    # acted outside permissions or instructions
    runtime_error = "runtime_error"    # the harness, server or model errored
    limit_exceeded = "limit_exceeded"  # message, token, time or turn limit hit
    unclassified = "unclassified"      # failed; no scorer assigned a class


class ModelIdentity(BaseModel):
    model: str = Field(description="Framework model string, e.g. hf/HuggingFaceTB/SmolLM2-135M-Instruct")
    hf_id: str | None = None
    hf_revision: str | None = None
    mlflow_model_id: str | None = Field(default=None, description="LoggedModel id when registered")
    lineage_kind: Literal["base", "finetuned", "quantised"] | None = None
    generate_config: dict[str, Any] = Field(default_factory=dict)


class DatasetIdentity(BaseModel):
    name: str
    path: str
    hash: str = Field(description="DVC hash, or sha256:<digest> with tracking=none")
    tracking: Literal["dvc", "none"]
    n_cases: int
    adjudicated: bool | None = Field(default=None, description="None when the set has no meta.yaml")
    meta: dict[str, Any] = Field(default_factory=dict, description="Contents of meta.yaml, if any")


class ToolEnvironment(BaseModel):
    server: str = Field(description="MLflow MCP registry name, <reverse-dns>/<slug>")
    version: str = Field(description="Registered semver of the server")
    tools: list[str]
    schema_digest: str = Field(description="sha256 over the tool definitions as registered")
    launch: dict[str, Any] = Field(default_factory=dict, description="Command, pin and checksum")


class FrameworkIdentity(BaseModel):
    name: str
    version: str
    eval_id: str | None = None
    run_id: str | None = None
    log_file: str | None = None


class ScorerIdentity(BaseModel):
    name: str
    version: str
    dimension: Dimension


class SampleResult(BaseModel):
    sample_id: str
    epoch: int = 1
    scores: dict[str, float | str] = Field(description="Scorer name to value")
    failure: FailureClass
    explanation: str | None = None
    trace_ref: str | None = Field(default=None, description="MLflow trace id or log location")
    tool_calls: int = 0
    tokens: dict[str, int] = Field(default_factory=dict)
    duration_seconds: float | None = None
    error: str | None = None


class Aggregate(BaseModel):
    scorer: str
    metric: str
    value: float
    stderr: float | None = None
    n: int


class EvalResult(BaseModel):
    schema_version: Literal[1] = SCHEMA_VERSION
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    model: ModelIdentity
    dataset: DatasetIdentity
    tools: list[ToolEnvironment]
    framework: FrameworkIdentity
    scorers: list[ScorerIdentity]
    samples: list[SampleResult]
    aggregates: list[Aggregate]
    execution: dict[str, Any] = Field(default_factory=dict, description="Execution conditions (provenance.capture)")

    def failure_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for s in self.samples:
            counts[s.failure.value] = counts.get(s.failure.value, 0) + 1
        return counts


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
