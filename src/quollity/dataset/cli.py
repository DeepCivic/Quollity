"""`quollity dataset derive | requests | prompts | split | audit`: register snapshot -> frames -> cases and training conversations.

    quollity dataset derive --snapshot SNAP --sample SAMPLE.parquet --out data/datasets/NAME   # frames.jsonl, calls.jsonl
    quollity register verify --calls data/datasets/NAME/calls.jsonl --intake INTAKE            # pin real tool answers
    quollity dataset split  --out data/datasets/NAME --observations INTAKE                     # cases.jsonl, train.jsonl
    quollity dataset audit  --out data/datasets/NAME                                           # exit 1 on any leak
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from quollity.dataset import assemble as AS
from quollity.dataset import audit as A
from quollity.dataset import build as B
from quollity.dataset import frames as F
from quollity.dataset import requests as R
from quollity.dataset import sysprompts as P
from quollity.dataset import split as S
from quollity.register import calls as C


def _derive(a: argparse.Namespace) -> int:
    out = Path(a.out)
    snap = F.Snapshot(a.snapshot)
    obs = B.Observations.load(a.observations)
    try:
        if a.assemble:
            frames = AS.derive(snap, a.sample, a.per_task, a.seed, obs, a.exclude_individuals)
        else:
            frames = F.derive(snap, a.sample, a.per_task, a.seed, a.exclude_individuals)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    out.mkdir(parents=True, exist_ok=True)
    (out / "frames.jsonl").write_text("".join(json.dumps(f, ensure_ascii=False, sort_keys=True) + "\n" for f in frames))
    # A call already pinned is not asked again: the second assemble pass only adds the screening calls.
    reqs = {json.dumps([r["server"], r["tool"], r["arguments"], r["entity_id"], r["expect"]], sort_keys=True): r
            for f in frames for r in f["calls"] if obs.get(C.Request.from_json(r).call) is None}
    (out / "calls.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for _, r in sorted(reqs.items())))
    (out / "derive.json").write_text(json.dumps({"snapshot": snap.id, "sample": str(a.sample), "per_task": a.per_task, "seed": a.seed,
                                                 "templates_version": F.TEMPLATES_VERSION, "exclude_individuals": a.exclude_individuals,
                                                 "assemble": a.assemble, "observations_used": len(obs)}, indent=1) + "\n")
    by: dict[str, int] = {}
    for f in frames:
        by[f"{f['task']}/{f['kind']}"] = by.get(f"{f['task']}/{f['kind']}", 0) + 1
    print(f"{len(frames)} frames, {len(reqs)} calls to pin, snapshot {snap.id}")
    for k, n in sorted(by.items()):
        print(f"  {k}: {n}")
    pending = sum(bool(f["facts"].get("pending")) for f in frames)
    if pending:
        print(f"{pending} frames wait on a pinned lookup: after verify, run derive again with --observations to plan their screening calls")
    print(f"next: quollity register verify --calls {out / 'calls.jsonl'} --intake <register>/intake/observations")
    return 0


def _split(a: argparse.Namespace) -> int:
    out = Path(a.out)
    frames = [json.loads(line) for line in (out / "frames.jsonl").read_text().splitlines() if line.strip()]
    obs = B.Observations.load(a.observations)
    replaced = R.apply(frames, out / "requests.jsonl")  # model-written requests, if `dataset requests` has been run
    if replaced:
        print(f"{replaced} of {len(frames)} frames use a model-written request; the rest keep their template question")
    split = S.assign(frames, a.eval_fraction, a.seed)
    prompts, prompts_meta = None, None
    if a.prompts:
        prompts = P.load(a.prompts, a.tools_dir)
        prompts_meta = {"path": a.prompts, "brief_version": P.BRIEF_VERSION, "train": [r["id"] for r in prompts["train"]],
                        "eval": [r["id"] for r in prompts["eval"]]}
        print(f"system prompts: {len(prompts['train'])} for training rows, {len(prompts['eval'])} held out for cases")
    result = S.emit(frames, split, obs, a.tools_dir, a.allow_unconfirmed, prompts, a.seed)
    meta = S.write(out, frames, split, result, obs, a.tools_dir, a.eval_fraction, a.seed, a.allow_unconfirmed, prompts_meta)
    print(f"{meta['frames']} frames: {meta['cases']} cases ({meta['cases_confirmed_by_tool']} confirmed by a tool run), "
          f"{meta['train_conversations']} training conversations, {len(result['held'])} held back")
    for reason, n in sorted(meta["held_back"].items(), key=lambda kv: -kv[1]):
        print(f"  held back {n:>4}: {reason}")
    for stratum, n in meta.get("thin_strata", {}).items():
        if stratum != "rule":
            print(f"  thin: {stratum} ({n['train']} training rows, {n['eval']} cases)")
    if not len(obs):
        print("no observations were given: no conversation can be built and no case is confirmed", file=sys.stderr)
    return 0


def _requests(a: argparse.Namespace) -> int:
    out = Path(a.out)
    frames = [json.loads(line) for line in (out / "frames.jsonl").read_text().splitlines() if line.strip()]
    if a.check_models:
        return _check_models(a.keys)
    models = a.model or ["gpt-oss-120b", "gpt-oss-20b", "sonnet"]
    budgets = {"groq": a.groq_budget, "anthropic": a.anthropic_budget}
    R.load_keys(a.keys)
    try:
        s = R.generate(frames, out, models, a.seed, budgets, a.max_tokens, a.limit, dry_run=a.dry_run)
    except RuntimeError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(json.dumps(s, indent=1))
    return 0


def _prompts(a: argparse.Namespace) -> int:
    if a.check_models:
        return _check_models(a.keys)
    R.load_keys(a.keys)
    budgets = {"groq": a.groq_budget, "anthropic": a.anthropic_budget}
    try:
        s = P.generate(Path(a.path), a.tools_dir, budgets, [Path(c) for c in a.spent_in], a.max_tokens, dry_run=a.dry_run)
    except RuntimeError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(json.dumps(s, indent=1))
    if not a.dry_run:
        print(f"next: read every prompt in {a.path}, then `quollity dataset split --prompts {a.path}`")
    return 0


def _check_models(keys: str) -> int:
    """Print whether each generator's model id is in its provider's list. Free calls; prints no key."""
    R.load_keys(keys)
    import anthropic
    from groq import Groq

    have = {"groq": {m.id for m in Groq().models.list().data}, "anthropic": {m.id for m in anthropic.Anthropic().models.list()}}
    bad = 0
    for name, g in R.GENERATORS.items():
        ok = g["model"] in have[g["provider"]]
        bad += not ok
        print(f"{'OK     ' if ok else 'MISSING'} {name}: {g['provider']} {g['model']}")
    if bad:
        for p, ids in have.items():
            print(f"{p} offers: {', '.join(sorted(ids))}")
    return 1 if bad else 0


def _audit(a: argparse.Namespace) -> int:
    checks = A.audit(Path(a.out))
    for c in checks:
        print(f"{c.status.upper():5} {c.name}: {c.detail}")
    return 1 if any(c.status == "fail" for c in checks) else 0


def register_cli(subparsers: argparse._SubParsersAction, name: str) -> None:
    p = subparsers.add_parser(name, help="derive cases and training conversations from a register snapshot")
    sub = p.add_subparsers(dest="dataset_command", required=True)

    d = sub.add_parser("derive", help="frames and the calls to pin, from a snapshot and a `register sample` set")
    d.add_argument("--snapshot", required=True, help="a register snapshot directory (see `quollity ingest check`)")
    d.add_argument("--sample", help="a `register sample` Parquet file (its .json sits beside it)")
    d.add_argument("--out", required=True)
    d.add_argument("--per-task", type=int, default=25, help="entities drawn from the snapshot for each snapshot-based task")
    d.add_argument("--seed", type=int, default=0)
    d.add_argument("--exclude-individuals", action="store_true", help="drop frames about natural persons (the register keeps them; this set may not need to)")
    d.add_argument("--assemble", action="store_true", help="derive the assemble task (abr + sanctions screening, decision 33) instead of the abr and gleif tasks")
    d.add_argument("--observations", help="pinned results: calls already in it are left out of calls.jsonl, and assemble takes each screening name from its pinned lookup")
    d.set_defaults(func=_derive)

    s = sub.add_parser("split", help="assign splits by family; write cases.jsonl and train.jsonl from pinned tool results")
    s.add_argument("--out", required=True, help="the directory `derive` wrote")
    s.add_argument("--observations", help="the register's intake/observations/ directory (or one Parquet file)")
    s.add_argument("--tools-dir", default="tools/mcp/schemas", help="discovered tool schemas shown to the model")
    s.add_argument("--eval-fraction", type=float, default=0.3)
    s.add_argument("--seed", type=int, default=0)
    s.add_argument("--prompts", help="a system-prompt pool from `dataset prompts` (decision 48); without it every row gets the default prompt")
    s.add_argument("--allow-unconfirmed", action="store_true",
                   help="also emit eval cases no tool run has confirmed (marked confirmed_by_tool: false). Not for a reported evaluation.")
    s.set_defaults(func=_split)

    r = sub.add_parser("requests", help="have models write each frame's request; checked by program, appended to requests.jsonl")
    r.add_argument("--out", required=True, help="the directory `derive` wrote")
    r.add_argument("--model", action="append", choices=sorted(R.GENERATORS), help="generator (repeatable); default all three")
    r.add_argument("--keys", default=".env")
    r.add_argument("--groq-budget", type=float, default=10.0, help="USD for all Groq models together")
    r.add_argument("--anthropic-budget", type=float, default=5.0)
    r.add_argument("--max-tokens", type=int, default=400)
    r.add_argument("--limit", type=int, help="write at most this many requests (use 10 first and read them)")
    r.add_argument("--seed", type=int, default=0)
    r.add_argument("--dry-run", action="store_true", help="print the worst-case cost and call nothing")
    r.add_argument("--check-models", action="store_true", help="confirm each model id against the provider's list, then stop")
    r.set_defaults(func=_requests)

    q = sub.add_parser("prompts", help="have models write the pool of system prompts (decision 48); checked by program")
    q.add_argument("--path", default="data/prompts/assemble-v1-system.jsonl", help="the pool; its cost log is written beside it")
    q.add_argument("--tools-dir", default="tools/mcp/schemas", help="a prompt may name only tools these schemas hold")
    q.add_argument("--spent-in", action="append", default=["data/datasets/assemble-v1/requests_cost.jsonl"],
                   help="cost logs whose spend counts against the same budgets (repeatable)")
    q.add_argument("--keys", default=".env")
    q.add_argument("--groq-budget", type=float, default=10.0, help="USD for all Groq models together")
    q.add_argument("--anthropic-budget", type=float, default=5.0)
    q.add_argument("--max-tokens", type=int, default=1200)
    q.add_argument("--dry-run", action="store_true", help="print the worst-case cost and call nothing")
    q.add_argument("--check-models", action="store_true", help="confirm each model id against the provider's list, then stop")
    q.set_defaults(func=_prompts)

    t = sub.add_parser("audit", help="fail if any identifier, name or near-duplicate crosses train and eval")
    t.add_argument("--out", required=True)
    t.set_defaults(func=_audit)
