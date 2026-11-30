"""`quollity report`: one evaluation's evidence as a Markdown document, from the record alone.

Decision 18. The report is derived, never a source: everything in it is read from the
contract artefact, the LoggedModel lineage, reviewer annotations and, with a baseline, the
paired comparison. It states what was not measured and what nobody reviewed in the same
place as the results, so a reader cannot take a rate without its caveats.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

import mlflow

from quollity import tracking
from quollity.eval import annotate, compare
from quollity.eval.contract import EvalResult

REPORT_PATH = "evaluation/report.md"


def lineage_chain(model_id: str | None, limit: int = 8) -> list[dict[str, Any]]:
    """The model and its ancestors, nearest first. Stops, and says so, at a parent that does not resolve."""
    chain: list[dict[str, Any]] = []
    seen: set[str] = set()
    while model_id and model_id not in seen and len(chain) < limit:
        seen.add(model_id)
        try:
            lm = mlflow.get_logged_model(model_id)
        except Exception:  # noqa: BLE001 - an unresolvable ancestor is reported, not fatal
            chain.append({"model_id": model_id, "name": None, "kind": None, "resolved": False})
            break
        tags = lm.tags or {}
        chain.append({"model_id": model_id, "name": lm.name, "kind": tags.get("quollity.lineage.kind"), "resolved": True,
                      "detail": tags.get("quollity.quant.method") or tags.get("quollity.hf.id") or tags.get("quollity.hf.base_id") or ""})
        model_id = tags.get("quollity.lineage.parent") or None
    return chain


def _pct(v: float) -> str:
    return f"{v * 100:.0f}%"


def _caveats(r: EvalResult, entries: list[dict[str, Any]]) -> list[str]:
    out = []
    if r.dataset.adjudicated is not True:
        out.append("The case set was **not adjudicated** when this ran: the expected answers have not been reviewed.")
    if r.dataset.tracking != "dvc":
        out.append("The case set is **not DVC-tracked**: its hash identifies the file, but the revision is not retrievable.")
    res = r.execution.get("resource") or {}
    if not res:
        out.append("Resource and energy use were **not recorded** for this run.")
    elif not res.get("energy_measured"):
        out.append("Energy was **not measured** (no readable instrument); no joule figure is given.")
    if not r.model.mlflow_model_id:
        out.append("No LoggedModel was named, so the model has **no lineage** in the record.")
    failed = sum(1 for s in r.samples if s.failure.value != "none")
    reviewed = {(e["sample_id"], e.get("epoch", 1)) for e in entries}
    unreviewed = sum(1 for s in r.samples if s.failure.value != "none" and (s.sample_id, s.epoch) not in reviewed)
    if failed and unreviewed:
        out.append(f"{unreviewed} of {failed} failed sample(s) have **no reviewer judgement**.")
    disputed = annotate.summary(entries)
    if disputed.get("scorer_wrong") or disputed.get("case_wrong"):
        out.append(f"Reviewers dispute {disputed.get('scorer_wrong', 0)} score(s) as scorer errors and {disputed.get('case_wrong', 0)} "
                   "as wrong cases. The rates below are **as recorded**, not corrected.")
    return out


def render(run_id: str, r: EvalResult, entries: list[dict[str, Any]], chain: list[dict[str, Any]],
           baseline: tuple[str, dict[str, Any]] | None = None) -> str:
    L: list[str] = [f"# Evaluation report: {r.model.model} on {r.dataset.name}", "",
                    f"Run `{run_id}`, contract v{r.schema_version}, written {r.created_at[:19]}Z. Derived from the MLflow record; not a source.", ""]
    caveats = _caveats(r, entries)
    L += ["## Read this first", ""] + ([f"- {c}" for c in caveats] if caveats else ["- No caveats: adjudicated, DVC-tracked, energy measured, failures reviewed."]) + [""]

    L += ["## Results", "", "| Scorer | Version | Rate | Applicable samples |", "| :--- | :--- | ---: | ---: |"]
    agg = {(a.scorer, a.metric): a.value for a in r.aggregates}
    for s in r.scorers:
        n = agg.get((s.name, "n_applicable"))
        rate = agg.get((s.name, "rate"))
        shown = "not applicable" if n == 0 or rate is None else _pct(rate)
        L.append(f"| {s.name} | {s.version} | {shown} | {'' if n is None else int(n)} |")
    ok = sum(1 for s in r.samples if s.failure.value == "none")
    L += ["", f"Successful samples: {ok} of {len(r.samples)}. Failures: "
          + (", ".join(f"{k} {v}" for k, v in sorted(r.failure_counts().items()) if k != "none") or "none") + ".", ""]

    res = r.execution.get("resource") or {}
    L += ["## Cost per successful task", ""]
    if not ok:
        L += ["No sample succeeded, so no per-success cost exists.", ""]
    else:
        L += ["| Measure | Value |", "| :--- | ---: |",
              f"| Tokens | {sum(s.tokens.get('total', 0) for s in r.samples) / ok:.0f} |",
              f"| Tool calls | {sum(s.tool_calls for s in r.samples) / ok:.2f} |"]
        if res.get("wall_seconds") is not None:
            L.append(f"| Seconds | {float(res['wall_seconds']) / ok:.2f} |")
        L.append(f"| Joules | {float(res['energy_joules']) / ok:.1f} ({res.get('energy_instrument')}) |" if res.get("energy_joules") is not None
                 else "| Joules | not measured |")
        L.append("")

    code = r.execution.get("code") or {}
    L += ["## What was evaluated", "", f"- Model string: `{r.model.model}`" + (f", HF id `{r.model.hf_id}`" if r.model.hf_id else "")]
    if chain:
        L.append("- Lineage, nearest first:")
        for c in chain:
            L.append(f"  - `{c['model_id']}` " + (f"{c['name']} ({c['kind'] or 'no lineage tag'}{', ' + c['detail'] if c.get('detail') else ''})" if c["resolved"] else "**not in this record**"))
    L += [f"- Case set: `{r.dataset.path}`, {r.dataset.n_cases} cases, hash `{r.dataset.hash}`, tracking {r.dataset.tracking}, adjudicated {r.dataset.adjudicated}",
          "- Tool environments: " + (", ".join(f"{t.server}@{t.version} (schema `{t.schema_digest[:12]}`)" for t in r.tools) or "none"),
          f"- Framework: {r.framework.name} {r.framework.version}",
          f"- Code revision: `{code.get('commit') or 'not recorded'}`" + (" with **uncommitted changes**" if code.get("dirty") else ""), ""]

    if baseline:
        base_id, c = baseline
        L += [f"## Against baseline `{base_id}`", "", f"Baseline model `{c['a']['model']}`. {c['aligned_samples']} aligned samples"
              + (f"; {c['unaligned']['only_a']} only in the baseline and {c['unaligned']['only_b']} only here are left out." if c["unaligned"]["only_a"] or c["unaligned"]["only_b"] else "."),
              "", "| Scorer | Pairs | Baseline | This run | Difference | 95% interval | McNemar p |", "| :--- | ---: | ---: | ---: | ---: | :--- | ---: |"]
        for name, e in c["scorers"].items():
            if not e["n"]:
                L.append(f"| {name} | 0 | | | | | |")
                continue
            p = f"{e['mcnemar_p']:.3f}" if "mcnemar_p" in e else "n/a"
            L.append(f"| {name} | {e['n']} | {_pct(e['rate_a'])} | {_pct(e['rate_b'])} | {e['diff_b_minus_a'] * 100:+.0f} pts "
                     f"| {e['ci95'][0] * 100:+.0f} to {e['ci95'][1] * 100:+.0f} pts | {p} |")
        L += ["", "A p-value above 0.05 means these samples do not distinguish the two runs; it does not mean they are equal.", ""]

    failed = [s for s in r.samples if s.failure.value != "none"]
    latest = {(e["sample_id"], e.get("epoch", 1)): e for e in entries}
    L += ["## Failed samples", ""]
    if not failed:
        L += ["None.", ""]
    else:
        L += ["| Sample | Failure | Explanation | Review |", "| :--- | :--- | :--- | :--- |"]
        for s in failed:
            e = latest.get((s.sample_id, s.epoch))
            review = f"{e['judgement']} ({e['reviewer']})" + (f": {e['note']}" if e.get("note") else "") if e else "not reviewed"
            L.append(f"| {s.sample_id} | {s.failure.value} | {(s.explanation or '').replace('|', '/')} | {review.replace('|', '/')} |")
        L.append("")
    return "\n".join(L)


def report(run_id: str, *, baseline: str | None = None, out: str | None = None, attach: bool = False) -> str:
    tracking.configure()
    r = compare.load_result(run_id)
    entries = annotate.load(run_id)
    cmp = (baseline, compare.compare(compare.load_result(baseline), r)) if baseline else None
    text = render(run_id, r, entries, lineage_chain(r.model.mlflow_model_id), cmp)
    if out:
        Path(out).write_text(text)
    if attach:
        mlflow.MlflowClient().log_text(run_id, text, REPORT_PATH)
    return text


def register(subparsers: argparse._SubParsersAction, name: str) -> None:
    p = subparsers.add_parser(name, help="one evaluation's evidence as Markdown: results with their caveats, lineage, failures, review")
    p.add_argument("run_id", help="evaluation run id")
    p.add_argument("--baseline", default=None, help="evaluation run to compare against (this run relative to it)")
    p.add_argument("--out", default=None, help="write the Markdown here (default: print)")
    p.add_argument("--attach", action="store_true", help=f"also log it on the run as {REPORT_PATH}")

    def run(a: argparse.Namespace) -> int:
        text = report(a.run_id, baseline=a.baseline, out=a.out, attach=a.attach)
        print(text if not a.out else f"wrote {a.out}")
        return 0

    p.set_defaults(func=run)
