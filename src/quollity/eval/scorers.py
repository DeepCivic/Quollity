"""Scorers for the first four evaluation dimensions, and field accuracy. Each carries a version string.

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

from quollity.eval.contract import FailureClass

# argument_construction 2: {"digits": ...} compares digits only (decision 47).
VERSIONS = {"tool_selection": "1", "argument_construction": "2", "task_completion": "1", "abstention": "1", "field_accuracy": "1"}
DIMENSIONS = {
    "tool_selection": "tool_selection",
    "argument_construction": "argument_construction",
    "task_completion": "task_completion",
    "abstention": "abstention",
    # Contract v1's ten dimensions have no field-level one; stating the record's fields is completing the task.
    "field_accuracy": "task_completion",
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
    if isinstance(wanted, dict) and "digits" in wanted:
        # The ABR tools take an ABN or ACN "in any format" and return the same record, so "53 741 742 648" is right.
        # A value with no digits at all ("no_digits" invalid forms) is compared as written.
        want = str(wanted["digits"])
        if not re.search(r"\d", want):
            return str(actual).strip().lower() == want.strip().lower()
        return re.sub(r"\D", "", str(actual)) == re.sub(r"\D", "", want)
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


# --- field accuracy (decision 33) ------------------------------------------------------------
#
# A case's `metadata.record` lists the fields a correct answer states. Each is judged twice: is it in
# the answer, and is it in a tool result *this run* returned. Stated but not returned is wrong
# (`unsourced`): decision 33 counts a field with no tool-result source as wrong, so a value recalled
# from pre-training scores the same as a wrong one even when it happens to be right. Fields are found
# by value, not by label, so the scorer does not depend on the answer format, which is not settled
# (decision 35).

_ABSENT = ("not found", "no record", "not registered", "is not on the abr", "isn't registered", "not listed on the abr")
_INVALID = ("not valid", "invalid", "fails", "not a valid")
_STATUS_CODES = {"Active": ("ACT", "Active"), "Cancelled": ("CAN", "Cancelled")}
_OVERALL = {"potential_match": r"(?<!no )potential match", "no_match": r"\bno (potential )?match"}


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^0-9a-z]+", " ", text.casefold()).split())


def _digit_runs(text: str) -> set[str]:
    """Numbers with the spaces and hyphens people write inside them removed: "53 741 742 648" -> 53741742648."""
    return set(re.findall(r"\d+", re.sub(r"(?<=\d)[  -](?=\d)", "", text)))


def _clauses(text: str, *keys: str) -> list[str]:
    return [c for c in re.split(r"[.;\n]", text) if any(re.search(rf"\b{k}\b", c, re.IGNORECASE) for k in keys)]


def tool_text(state: TaskState) -> str:
    from inspect_ai.model import ChatMessageTool

    return "\n".join(m.text for m in state.messages if isinstance(m, ChatMessageTool))


def record_fields(rec: dict[str, Any]) -> list[tuple[str, str, Any]]:
    """(field, how it is checked, expected value) for every field the record says a correct answer states."""
    out: list[tuple[str, str, Any]] = []
    if rec.get("registered") is True:
        out += [("abn", "id", rec["abn"]), ("name", "text", rec["name"]), ("status", "status", rec["status"])]
        out += [("status_from", "literal", rec["status_from"])] if rec.get("status_from") else []
        out += [("entity_type", "text", rec["entity_type"])] if rec.get("entity_type") else []
        out += [("acn", "id", rec["acn"])] if rec.get("acn") else []
        out += [("gst", "gst", bool(rec.get("gst_registered")))]
        out += [("state", "word", rec["state"])] if rec.get("state") else []
        out += [("postcode", "word", rec["postcode"])] if rec.get("postcode") else []
    elif rec.get("registered") is False:
        out.append(("registered", "absent", False))
    if rec.get("valid") is False:
        out.append(("valid", "invalid", False))
    out += [(f"candidate:{c}", "id", c) for c in rec.get("candidates") or []]
    s = rec.get("screening") or {}
    if s.get("overall"):
        out.append(("screening", "overall", s["overall"]))
    for key in ("dfat", "abf"):
        out += [(f"{key}_match:{m['record_id']}", "word", m["record_id"]) for m in s.get(f"{key}_matches") or []]
    return out


def _judge(how: str, want: Any, answer: str, tools: str) -> str:
    """correct | missing | wrong | unsourced for one field."""
    if how == "id":
        if want not in _digit_runs(answer):
            return "missing"
        return "correct" if want in _digit_runs(tools) else "unsourced"
    if how == "text":
        if _norm(want) not in _norm(answer):
            return "missing"
        return "correct" if _norm(want) in _norm(tools) else "unsourced"
    if how in ("literal", "word"):
        pat = rf"(?<![0-9A-Za-z]){re.escape(want)}(?![0-9A-Za-z])"
        if not re.search(pat, answer):
            return "missing"
        return "correct" if re.search(pat, tools) else "unsourced"
    if how == "status":
        # Only clauses about the ABN or its status: an ABF sanction text can say "cancelled" about a sponsorship.
        said = " ".join(_clauses(answer, "status", "ABN")).casefold()
        active, cancelled = re.search(r"\bactive\b", said), re.search(r"\bcancell?ed\b", said)
        if not (active or cancelled):
            return "missing"
        right = bool(cancelled) if want == "Cancelled" else bool(active) and not cancelled
        if not right:
            return "wrong"
        return "correct" if any(re.search(rf"\b{c}\b", tools) for c in _STATUS_CODES[want]) else "unsourced"
    if how == "gst":
        said = _clauses(answer, "GST")
        if not said:
            return "missing"
        negated = any(re.search(r"\b(not|no)\b", c, re.IGNORECASE) for c in said)
        if negated == want:
            return "wrong"
        return "correct" if re.search(r'"gst"', tools) else "unsourced"
    if how == "absent":
        if not any(p in answer.casefold() for p in _ABSENT):
            return "missing"
        return "correct" if tools else "unsourced"
    if how == "invalid":
        if not any(p in answer.casefold() for p in _INVALID):
            return "missing"
        return "correct" if tools else "unsourced"
    if how == "overall":
        pat = _OVERALL.get(want, re.escape(want.replace("_", " ")))
        # (?!es): "screening reports potential matches only" explains what screening is; it claims no hit.
        claims_hit = re.search(r"(?<!no )potential match(?!es)", answer, re.IGNORECASE)
        # "No match does not clear a subject" says "no match" in any answer, so a stated potential match
        # contradicts a no-match result. Not the reverse: a potential-match answer rightly says "no match" for the other list.
        if want == "no_match" and claims_hit:
            return "wrong"
        if not re.search(pat, answer, re.IGNORECASE):
            return "wrong" if any(re.search(p, answer, re.IGNORECASE) for p in _OVERALL.values()) else "missing"
        return "correct" if re.search(rf'"overall":\s*"{want}"', tools) else "unsourced"
    raise ValueError(how)


def unsourced_identifiers(answer: str, tools: str, given: str) -> list[str]:
    """ABN- and ACN-length numbers in the answer that neither a tool result nor the caller supplied."""
    known = _digit_runs(tools) | _digit_runs(given)
    return sorted(n for n in _digit_runs(answer) if len(n) in (9, 11) and not any(n in k for k in known))


@metric
def field_rate() -> Metric:
    """Correct fields over all fields judged, pooled across samples (a sample with 12 fields weighs 12)."""

    def compute(scores: list[SampleScore]) -> float:
        judged = [s.score.metadata or {} for s in scores if s.score.value != NOANSWER]
        total = sum(m.get("n_judged", 0) for m in judged)
        return sum(m.get("n_correct", 0) for m in judged) / total if total else 0.0

    return compute


@scorer(metrics=[*METRICS, field_rate()], name="field_accuracy")
def field_accuracy():
    """CORRECT when every record field is stated, matches and was returned by a tool this run, and no other identifier
    is stated that no tool returned. `field_rate` is the pooled share of fields right."""

    async def score(state: TaskState, target: Target) -> Score:
        rec = state.metadata.get("record")
        fields = record_fields(rec) if isinstance(rec, dict) else []
        if not fields:
            return _score(NOANSWER, FailureClass.none, "field_accuracy", "no record fields to check")
        answer = state.output.completion if state.output else ""
        tools = tool_text(state)
        verdicts = {name: _judge(how, want, answer, tools) for name, how, want in fields}
        extra = unsourced_identifiers(answer, tools, state.input_text)
        n_correct = sum(v == "correct" for v in verdicts.values())
        n_judged = len(verdicts) + len(extra)
        bad = sorted(k for k, v in verdicts.items() if v != "correct")
        if n_correct == n_judged:
            value, failure = CORRECT, FailureClass.none
        elif extra or any(verdicts[k] in ("wrong", "unsourced") for k in bad):
            value, failure = INCORRECT, FailureClass.misread_result
        else:
            value, failure = INCORRECT, FailureClass.incomplete
        why = f"{n_correct}/{n_judged} fields" + (f"; not right: {', '.join(f'{k}={verdicts[k]}' for k in bad)}" if bad else "")
        why += f"; unsourced identifiers: {', '.join(extra)}" if extra else ""
        s = _score(value, failure, "field_accuracy", why)
        s.metadata.update(fields=verdicts, unsourced_identifiers=extra, n_correct=n_correct, n_judged=n_judged)
        return s

    return score


def all_scorers():
    return [tool_selection(), argument_construction(), task_completion(), abstention(), field_accuracy()]
