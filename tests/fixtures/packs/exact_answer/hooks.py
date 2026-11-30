"""Hooks of the test-only `exact-answer` pack: one model turn, scored by Inspect's own `includes`."""

from __future__ import annotations

from typing import Any

from quollity.eval import cases as C
from quollity.eval.adjudicate import Finding
from quollity.eval.contract import ScorerIdentity


def environments(options: dict[str, Any]) -> list[Any]:
    return []  # no tools; and `servers`, which every pack is handed, is ignored


def inspect_task(dataset: str, options: dict[str, Any]) -> Any:
    from inspect_ai import Task
    from inspect_ai.scorer import includes
    from inspect_ai.solver import generate

    return Task(dataset=C.to_samples(C.load_cases(dataset)), solver=generate(), scorer=includes(), name="exact_answer", version=1)


def scorer_identities() -> list[ScorerIdentity]:
    # The v1 contract makes every scorer name one of ten tool-use dimensions; this is the nearest (see decision 41).
    return [ScorerIdentity(name="includes", version="1", dimension="task_completion")]


def check_case(case: C.Case) -> list[Finding]:
    return [] if case.expected.answer else [Finding("error", "no_answer", "exact-answer needs expected.answer", case.id)]


def check_set(cases: list[C.Case], registry: bool) -> list[Finding]:
    return []
