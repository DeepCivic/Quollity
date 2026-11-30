"""`quollity compare`: paired comparison of two evaluation runs from their contract records.

Works from evaluation/result-v1.json on each run, so any engine that writes the contract
is comparable. Samples are aligned by (sample_id, epoch); per scorer, only pairs where
both runs have an applicable score count. Binary scores get McNemar's exact test on the
discordant pairs; the mean difference gets a bootstrap confidence interval. Pairwise only:
multi-model statistics are deferred (decision 9).
"""

from __future__ import annotations

import argparse
import json
import math
import random
from pathlib import Path
from typing import Any

import mlflow

from quollity import tracking
from quollity.eval.contract import ARTIFACT_PATH, EvalResult


def load_result(run_id: str) -> EvalResult:
    from mlflow.exceptions import MlflowException

    try:
        local = mlflow.artifacts.download_artifacts(run_id=run_id, artifact_path=ARTIFACT_PATH)
    except MlflowException as e:
        raise ValueError(
            f"run {run_id} has no {ARTIFACT_PATH}; pass the run `quollity eval` printed, not "
            "inspect-mlflow's parent run (named inspect-<id>)"
        ) from e
    return EvalResult.model_validate_json(Path(local).read_text())


def mcnemar_exact(b01: int, b10: int) -> float:
    """Two-sided exact p-value for discordant counts (A right/B wrong vs A wrong/B right)."""
    n = b01 + b10
    if n == 0:
        return 1.0
    k = min(b01, b10)
    tail = sum(math.comb(n, i) for i in range(0, k + 1)) / 2**n
    return min(1.0, 2 * tail)


def bootstrap_ci(diffs: list[float], iters: int = 2000, seed: int = 0, alpha: float = 0.05) -> tuple[float, float]:
    if not diffs:
        return (0.0, 0.0)
    rng = random.Random(seed)
    means = sorted(sum(rng.choice(diffs) for _ in diffs) / len(diffs) for _ in range(iters))
    lo, hi = means[int(alpha / 2 * iters)], means[min(iters - 1, int((1 - alpha / 2) * iters))]
    return (lo, hi)


def compare(a: EvalResult, b: EvalResult) -> dict[str, Any]:
    by_a = {(s.sample_id, s.epoch): s for s in a.samples}
    by_b = {(s.sample_id, s.epoch): s for s in b.samples}
    keys = sorted(set(by_a) & set(by_b))
    scorers = sorted({sc.name for sc in a.scorers} | {sc.name for sc in b.scorers})
    out: dict[str, Any] = {
        "a": {"run": a.framework.run_id, "model": a.model.model, "failures": a.failure_counts()},
        "b": {"run": b.framework.run_id, "model": b.model.model, "failures": b.failure_counts()},
        "aligned_samples": len(keys),
        "unaligned": {"only_a": len(set(by_a) - set(by_b)), "only_b": len(set(by_b) - set(by_a))},
        "scorers": {},
    }
    for name in scorers:
        pairs = []
        for k in keys:
            va, vb = by_a[k].scores.get(name), by_b[k].scores.get(name)
            if isinstance(va, (int, float)) and isinstance(vb, (int, float)):
                pairs.append((float(va), float(vb)))
        if not pairs:
            out["scorers"][name] = {"n": 0}
            continue
        ra = sum(p[0] for p in pairs) / len(pairs)
        rb = sum(p[1] for p in pairs) / len(pairs)
        diffs = [p[1] - p[0] for p in pairs]
        binary = all(p[0] in (0.0, 1.0) and p[1] in (0.0, 1.0) for p in pairs)
        entry: dict[str, Any] = {
            "n": len(pairs),
            "rate_a": ra,
            "rate_b": rb,
            "diff_b_minus_a": rb - ra,
            "ci95": bootstrap_ci(diffs),
        }
        if binary:
            b01 = sum(1 for p in pairs if p[0] == 1.0 and p[1] == 0.0)
            b10 = sum(1 for p in pairs if p[0] == 0.0 and p[1] == 1.0)
            entry.update({"discordant_a_only": b01, "discordant_b_only": b10, "mcnemar_p": mcnemar_exact(b01, b10)})
        out["scorers"][name] = entry
    return out


def as_markdown(c: dict[str, Any]) -> str:
    lines = [
        f"A: {c['a']['model']} (run {c['a']['run']})  B: {c['b']['model']} (run {c['b']['run']})",
        f"aligned samples: {c['aligned_samples']}  only in A: {c['unaligned']['only_a']}  only in B: {c['unaligned']['only_b']}",
        "",
        "| scorer | n | rate A | rate B | B - A | 95% CI | McNemar p |",
        "| :--- | ---: | ---: | ---: | ---: | :--- | ---: |",
    ]
    for name, e in c["scorers"].items():
        if e["n"] == 0:
            lines.append(f"| {name} | 0 | | | | | |")
            continue
        p = f"{e['mcnemar_p']:.3f}" if "mcnemar_p" in e else "n/a"
        lines.append(
            f"| {name} | {e['n']} | {e['rate_a']:.3f} | {e['rate_b']:.3f} | {e['diff_b_minus_a']:+.3f} "
            f"| [{e['ci95'][0]:+.3f}, {e['ci95'][1]:+.3f}] | {p} |"
        )
    lines += ["", f"failures A: {c['a']['failures']}", f"failures B: {c['b']['failures']}"]
    return "\n".join(lines)


def run(run_a: str, run_b: str, out: str | None, attach: bool) -> dict[str, Any]:
    tracking.configure()
    c = compare(load_result(run_a), load_result(run_b))
    print(as_markdown(c))
    if out:
        Path(out).write_text(json.dumps(c, indent=2))
    if attach:
        with mlflow.start_run(run_id=run_b):
            mlflow.log_dict(c, f"evaluation/compare-vs-{run_a}.json")
            mlflow.set_tag("quollity.compared_to", run_a)
    return c


def register(subparsers: argparse._SubParsersAction, name: str) -> None:
    p = subparsers.add_parser(name, help="paired comparison of two evaluation runs (B relative to A)")
    p.add_argument("run_a", help="baseline run id")
    p.add_argument("run_b", help="candidate run id")
    p.add_argument("--out", default=None, help="write the comparison JSON here")
    p.add_argument("--attach", action="store_true", help="also log the comparison onto run B")
    p.set_defaults(func=lambda a: run(a.run_a, a.run_b, a.out, a.attach) and 0)
