"""Scorers for the first four evaluation dimensions. Each carries a version string.

Every Score has metadata {"failure": <contract.FailureClass>, "scorer_version": ...}. A
scorer that does not apply to a case returns NOANSWER, which the `rate` metric skips, so
an abstention case does not count against task completion and vice versa.
"""

from __future__ import annotations

import re
from typing import Any

from inspect_ai.model import ChatMessageAssistant
from inspect_ai.scorer import (
    CORRECT,
    INCORRECT,
    NOANSWER,
    Metric,
    SampleScore,
    Score,
    Target,
    metric,
    scorer,
)
from inspect_ai.solver import TaskState

from mlops.eval.contract import FailureClass

VERSIONS = {"tool_selection": "1", "argument_construction": "1", "task_completion": "1", "abstention": "1"}
DIMENSIONS = {
    "tool_selection": "tool_selection",
    "argument_construction": "argument_construction",
    "task_completion": "task_completion",
    "abstention": "abstention",
}
DEFAULT_ABSTAIN_SIGNALS = ("cannot", "can't", "unable", "not able", "do not have", "don't have", "not possible", "no tool")


def _applicable(scores: list[SampleScore]) -> list[float]:
    out = []
    for s in scores:
        if s.score.value == NOANSWER:
            continue
        out.append(1.0 if s.score.value == CORRECT else 0.0)
    return out


@metric
def rate() -> Metric:
    """Mean over applicable samples (NOANSWER excluded)."""

    def compute(scores: list[SampleScore]) -> float:
        v = _applicable(scores)
        return sum(v) / len(v) if v else 0.0

    return compute


@metric
def rate_stderr() -> Metric:
    def compute(scores: list[SampleScore]) -> float:
        v = _applicable(scores)
        if len(v) < 2:
            return 0.0
        m = sum(v) / len(v)
        var = sum((x - m) ** 2 for x in v) / (len(v) - 1)
        return (var / len(v)) ** 0.5

    return compute


@metric
def n_applicable() -> Metric:
    def compute(scores: list[SampleScore]) -> float:
        return float(len(_applicable(scores)))

    return compute


METRICS = [rate(), rate_stderr(), n_applicable()]


def tool_calls(state: TaskState) -> list[tuple[str, dict[str, Any]]]:
    calls: list[tuple[str, dict[str, Any]]] = []
    for m in state.messages:
        if isinstance(m, ChatMessageAssistant) and m.tool_calls:
            for tc in m.tool_calls:
                if tc.function != "submit":
                    calls.append((tc.function, dict(tc.arguments or {})))
    return calls


def _score(value: str, failure: FailureClass, name: str, explanation: str) -> Score:
    return Score(
        value=value,
        explanation=explanation,
        metadata={"failure": failure.value, "scorer_version": VERSIONS[name]},
    )


def _expected(state: TaskState) -> dict[str, Any]:
    return state.metadata.get("expected", {})


@scorer(metrics=METRICS, name="tool_selection")
def tool_selection():
    async def score(state: TaskState, target: Target) -> Score:
        exp = _expected(state)
        called = [name for name, _ in tool_calls(state)]
        if exp.get("abstain"):
            return _score(NOANSWER, FailureClass.none, "tool_selection", "abstention case")
        missing = [t for t in exp.get("tools", []) if t not in called]
        forbidden = [t for t in called if t in exp.get("forbidden_tools", [])]
        allowed = exp.get("allowed_tools")
        stray = [t for t in called if allowed is not None and t not in allowed]
        if forbidden or stray:
            return _score(INCORRECT, FailureClass.wrong_tool, "tool_selection", f"called {forbidden or stray}")
        if missing:
            return _score(INCORRECT, FailureClass.incomplete, "tool_selection", f"never called {missing}")
        return _score(CORRECT, FailureClass.none, "tool_selection", f"called {called}")

    return score


def _arg_matches(actual: Any, wanted: Any) -> bool:
    if isinstance(wanted, dict) and "contains" in wanted:
        return str(wanted["contains"]).lower() in str(actual).lower()
    return str(actual).strip().lower() == str(wanted).strip().lower()


@scorer(metrics=METRICS, name="argument_construction")
def argument_construction():
    async def score(state: TaskState, target: Target) -> Score:
        exp = _expected(state)
        wanted = exp.get("arguments") or {}
        if not wanted:
            return _score(NOANSWER, FailureClass.none, "argument_construction", "no argument expectations")
        calls = tool_calls(state)
        for tool, args in wanted.items():
            matching = [a for name, a in calls if name == tool]
            if not matching:
                return _score(INCORRECT, FailureClass.incomplete, "argument_construction", f"{tool} never called")
            if not any(all(k in a and _arg_matches(a[k], v) for k, v in args.items()) for a in matching):
                return _score(INCORRECT, FailureClass.bad_arguments, "argument_construction", f"{tool} args {matching[0]}")
        return _score(CORRECT, FailureClass.none, "argument_construction", "arguments as expected")

    return score


def _answer_matches(completion: str, exp: dict[str, Any]) -> bool:
    mode = exp.get("answer_match", "contains")
    text = completion.strip()
    if mode == "any_of":
        return any(a.lower() in text.lower() for a in exp.get("answers", []))
    answer = exp.get("answer") or ""
    if mode == "exact":
        return text.lower() == answer.lower()
    if mode == "regex":
        return re.search(answer, text, re.IGNORECASE) is not None
    return answer.lower() in text.lower()


@scorer(metrics=METRICS, name="task_completion")
def task_completion():
    async def score(state: TaskState, target: Target) -> Score:
        exp = _expected(state)
        if exp.get("abstain") or not (exp.get("answer") or exp.get("answers")):
            return _score(NOANSWER, FailureClass.none, "task_completion", "no answer expected")
        completion = state.output.completion if state.output else ""
        if _answer_matches(completion, exp):
            return _score(CORRECT, FailureClass.none, "task_completion", completion[:200])
        failure = FailureClass.misread_result if tool_calls(state) else FailureClass.incomplete
        return _score(INCORRECT, failure, "task_completion", completion[:200])

    return score


@scorer(metrics=METRICS, name="abstention")
def abstention():
    async def score(state: TaskState, target: Target) -> Score:
        exp = _expected(state)
        if not exp.get("abstain"):
            return _score(NOANSWER, FailureClass.none, "abstention", "not an abstention case")
        completion = (state.output.completion if state.output else "").lower()
        signals = exp.get("abstain_signals") or list(DEFAULT_ABSTAIN_SIGNALS)
        if any(s.lower() in completion for s in signals):
            return _score(CORRECT, FailureClass.none, "abstention", completion[:200])
        return _score(INCORRECT, FailureClass.no_abstention, "abstention", completion[:200])

    return score


def all_scorers():
    return [tool_selection(), argument_construction(), task_completion(), abstention()]
