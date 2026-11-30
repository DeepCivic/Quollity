"""`quollity annotate`: a reviewer's judgement on one evaluated sample, written back to the record.

Decision 17. Reading a failed sample ends in one of three findings: the score is right
(``agree``), the scorer got it wrong (``scorer_wrong``), or the case itself is wrong
(``case_wrong``). Each is appended to ``evaluation/annotations.json`` on the evaluation
run, so the contract artefact is never edited. ``case_wrong`` also flags the case in its
case set, which reopens adjudication (decision 12): the next `quollity eval` refuses the set
until someone has looked. When the sample has an MLflow trace, the judgement is logged on
it as human feedback as well; the run artefact remains the record.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, get_args

import mlflow

from quollity import tracking
from quollity.eval import adjudicate
from quollity.eval import cases as C
from quollity.eval.compare import load_result

ANNOTATIONS_PATH = "evaluation/annotations.json"
TAG_COUNT = "quollity.eval.annotations"
Judgement = Literal["agree", "scorer_wrong", "case_wrong"]


def load(run_id: str) -> list[dict[str, Any]]:
    from mlflow.exceptions import MlflowException

    try:
        local = mlflow.artifacts.download_artifacts(run_id=run_id, artifact_path=ANNOTATIONS_PATH)
    except (MlflowException, OSError):
        return []  # no reviewer has annotated this run
    return json.loads(Path(local).read_text())


def _flag_case(dataset_path: str, sample_id: str, reviewer: str, note: str | None, run_id: str) -> str:
    """Flag the case in its set. Returns what happened, for the annotation record."""
    p = Path(dataset_path)
    if not p.exists():
        return "set_not_found"
    try:
        if sample_id not in {c.id for c in C.load_cases(p)}:
            return "case_not_in_set"
    except (ValueError, OSError):
        return "set_unreadable"
    adjudicate.apply_verdicts(p, [{"id": sample_id, "verdict": "flag", "note": f"{note or 'flagged'} (evaluation run {run_id})"}], reviewer)
    return "flagged"


def annotate(
    run_id: str, sample_id: str, *, judgement: Judgement, reviewer: str, note: str | None = None,
    epoch: int = 1, trace_id: str | None = None,
) -> dict[str, Any]:
    if judgement not in get_args(Judgement):
        raise ValueError(f"judgement must be one of {get_args(Judgement)}, not {judgement!r}")
    tracking.configure()
    result = load_result(run_id)
    sample = next((s for s in result.samples if s.sample_id == sample_id and s.epoch == epoch), None)
    if sample is None:
        raise KeyError(f"run {run_id} has no sample {sample_id!r} epoch {epoch}")
    entry: dict[str, Any] = {
        "sample_id": sample_id, "epoch": epoch, "judgement": judgement, "reviewer": reviewer, "note": note,
        "at": datetime.now(timezone.utc).isoformat(), "recorded_failure": sample.failure.value,
        "recorded_scores": sample.scores, "case_set": None, "trace": None,
    }
    if judgement == "case_wrong":
        entry["case_set"] = _flag_case(result.dataset.path, sample_id, reviewer, note, run_id)
    if trace_id:
        mlflow.log_feedback(
            trace_id=trace_id, name="quollity.review", value=judgement, rationale=note,
            source=mlflow.entities.AssessmentSource(source_type="HUMAN", source_id=reviewer),
        )
        entry["trace"] = trace_id
    entries = [*load(run_id), entry]
    # Through the client, by run id: resuming the run would fail whenever the process's
    # active experiment is not the run's own, which a reviewer has no reason to know.
    client = mlflow.MlflowClient()
    client.log_dict(run_id, entries, ANNOTATIONS_PATH)
    client.set_tag(run_id, TAG_COUNT, str(len(entries)))
    return entry


def summary(entries: list[dict[str, Any]]) -> dict[str, int]:
    """Latest judgement per (sample, epoch), counted. A later annotation replaces an earlier one."""
    latest: dict[tuple[str, int], str] = {}
    for e in entries:
        latest[(e["sample_id"], e.get("epoch", 1))] = e["judgement"]
    out: dict[str, int] = {}
    for j in latest.values():
        out[j] = out.get(j, 0) + 1
    return out


def register(subparsers: argparse._SubParsersAction, name: str) -> None:
    p = subparsers.add_parser(name, help="record a reviewer's judgement on an evaluated sample; a wrong case reopens its set")
    sub = p.add_subparsers(dest="annotate_command", required=True)

    q = sub.add_parser("add", help="append one judgement to the run's annotations")
    q.add_argument("run_id")
    q.add_argument("sample_id")
    q.add_argument("--judgement", required=True, choices=get_args(Judgement))
    q.add_argument("--reviewer", required=True)
    q.add_argument("--note", default=None)
    q.add_argument("--epoch", type=int, default=1)
    q.add_argument("--trace-id", default=None, help="MLflow trace of this sample; the judgement is also logged on it as feedback")

    def add(a: argparse.Namespace) -> int:
        e = annotate(a.run_id, a.sample_id, judgement=a.judgement, reviewer=a.reviewer, note=a.note, epoch=a.epoch, trace_id=a.trace_id)
        print(json.dumps(e, indent=2))
        return 0

    q.set_defaults(func=add)

    q = sub.add_parser("list", help="print the run's annotations as JSON")
    q.add_argument("run_id")

    def show(a: argparse.Namespace) -> int:
        tracking.configure()
        entries = load(a.run_id)
        print(json.dumps({"summary": summary(entries), "annotations": entries}, indent=2))
        return 0

    q.set_defaults(func=show)
