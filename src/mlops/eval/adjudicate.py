"""`mlops adjudicate`: quality checks and human verdicts on a case set, kept in the set itself.

Decision 12: adjudication is data in the case set, not a record in a labeling service. Each
reviewed case carries ``metadata.adjudication`` (verdict, reviewer, date, note) and
``adjudicated: true``; rejected cases move to ``rejected.jsonl`` so the evidence of what
was discarded stays with the set. ``finalise`` writes ``adjudicated: true`` into meta.yaml
only when every remaining case has a verdict, which is what `mlops eval` checks before it
will run a set without ``--allow-unadjudicated``. A later ``flag`` on a case (from an
evaluation reviewer, see `mlops annotate`) clears its verdict, so the set drops back to
unadjudicated until someone looks again.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Literal

import yaml

from mlops.eval import cases as C

REJECTED_FILE = "rejected.jsonl"
Verdict = Literal["accept", "edit", "reject", "flag"]


# --- reading and writing a set -------------------------------------------------------------

def _cases_file(set_path: str | Path) -> Path:
    p = Path(set_path)
    return p / C.CASES_FILE if p.is_dir() else p


def write_cases(set_path: str | Path, cases: list[C.Case]) -> Path:
    f = _cases_file(set_path)
    with f.open("w") as fh:
        for c in cases:
            fh.write(json.dumps(c.model_dump(exclude_none=True), ensure_ascii=False) + "\n")
    return f


def _append_rejected(set_path: str | Path, cases: list[C.Case]) -> None:
    f = C.set_dir(set_path) / REJECTED_FILE
    with f.open("a") as fh:
        for c in cases:
            fh.write(json.dumps(c.model_dump(exclude_none=True), ensure_ascii=False) + "\n")


def _write_meta(set_path: str | Path, meta: dict[str, Any]) -> None:
    (C.set_dir(set_path) / C.META_FILE).write_text(yaml.safe_dump(meta, sort_keys=False))


def verdict_of(case: C.Case) -> dict[str, Any] | None:
    v = case.metadata.get("adjudication")
    return v if isinstance(v, dict) and v.get("verdict") else None


# --- status ---------------------------------------------------------------------------------

@dataclass
class Status:
    path: str
    n_cases: int
    n_accepted: int
    n_edited: int
    n_flagged: int
    n_pending: int
    n_rejected: int           # lines in rejected.jsonl
    meta_adjudicated: bool | None
    complete: bool            # every remaining case has accept or edit
    pending_ids: list[str] = field(default_factory=list)
    flagged_ids: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


def status(set_path: str | Path) -> Status:
    cases = C.load_cases(set_path)
    verdicts = {c.id: (verdict_of(c) or {}).get("verdict") for c in cases}
    rejected = C.set_dir(set_path) / REJECTED_FILE
    n_rejected = sum(1 for line in rejected.read_text().splitlines() if line.strip()) if rejected.is_file() else 0
    meta = C.read_meta(set_path) or {}
    pending = [i for i, v in verdicts.items() if v not in ("accept", "edit")]
    flagged = [i for i, v in verdicts.items() if v == "flag"]
    return Status(
        path=str(set_path),
        n_cases=len(cases),
        n_accepted=sum(1 for v in verdicts.values() if v == "accept"),
        n_edited=sum(1 for v in verdicts.values() if v == "edit"),
        n_flagged=len(flagged),
        n_pending=len(pending) - len(flagged),
        n_rejected=n_rejected,
        meta_adjudicated=meta.get("adjudicated") if "adjudicated" in meta else None,
        complete=not pending,
        pending_ids=pending,
        flagged_ids=flagged,
    )


# --- verdicts -------------------------------------------------------------------------------

def apply_verdicts(
    set_path: str | Path, verdicts: list[dict[str, Any]], reviewer: str, note: str | None = None
) -> Status:
    """Apply [{id, verdict, note?, expected?, input?}] to the set and rewrite it.

    ``accept`` and ``edit`` mark the case adjudicated (``edit`` may replace ``expected`` and
    ``input``); ``reject`` moves it to rejected.jsonl; ``flag`` clears any verdict and keeps
    the note so a reviewer can see why. Unknown ids are an error, nothing is written.
    """
    cases = C.load_cases(set_path)
    by_id = {c.id: c for c in cases}
    unknown = [v["id"] for v in verdicts if v["id"] not in by_id]
    if unknown:
        raise KeyError(f"{set_path}: no such case(s): {unknown}")
    today = date.today().isoformat()
    rejected: list[C.Case] = []
    for v in verdicts:
        case = by_id[v["id"]]
        kind: Verdict = v["verdict"]
        record = {"verdict": kind, "reviewer": reviewer, "date": today, "note": v.get("note") or note}
        if kind == "reject":
            case.metadata["adjudication"] = record
            case.adjudicated = False
            rejected.append(case)
            continue
        if kind == "edit":
            if "expected" in v:
                case.expected = C.Expected.model_validate(v["expected"])
            if "input" in v:
                case.input = v["input"]
            record["edited"] = [k for k in ("expected", "input") if k in v]
        if kind == "flag":
            flags = list(case.metadata.get("adjudication", {}).get("flags") or [])
            flags.append({"reviewer": reviewer, "date": today, "note": v.get("note") or note})
            record = {"verdict": "flag", "reviewer": reviewer, "date": today, "flags": flags}
            case.adjudicated = False
        else:
            case.adjudicated = True
        case.metadata["adjudication"] = record
    kept = [c for c in cases if c.id not in {r.id for r in rejected}]
    if rejected:
        _append_rejected(set_path, rejected)
    write_cases(set_path, kept)
    # Any verdict invalidates a previous finalisation; `finalise` re-asserts it.
    meta = C.read_meta(set_path)
    if meta is not None and meta.get("adjudicated"):
        meta["adjudicated"] = False
        _write_meta(set_path, meta)
    return status(set_path)


def finalise(set_path: str | Path, reviewer: str) -> Status:
    st = status(set_path)
    if not st.complete:
        raise ValueError(
            f"{set_path}: {len(st.pending_ids)} case(s) without an accept/edit verdict "
            f"(flagged: {st.flagged_ids[:5]}, pending: {st.pending_ids[:5]})"
        )
    meta = C.read_meta(set_path) or {"schema_version": 1}
    meta["adjudicated"] = True
    meta["adjudication"] = {
        "finalised_by": reviewer,
        "date": date.today().isoformat(),
        "n_cases": st.n_cases,
        "n_accepted": st.n_accepted,
        "n_edited": st.n_edited,
        "n_rejected": st.n_rejected,
    }
    _write_meta(set_path, meta)
    return status(set_path)


# --- quality checks -------------------------------------------------------------------------

@dataclass
class Finding:
    level: Literal["error", "warn", "info"]
    check: str
    message: str
    case_id: str | None = None


def _norm(text: str) -> str:
    return " ".join(text.lower().split())


def _registered_tools(keys: list[str]) -> dict[str, dict[str, dict[str, Any]]] | None:
    """{server key: {tool name: input_schema}} from MLflow's registry; None if unreachable."""
    try:
        from mlflow.genai import mcp_servers as reg

        from mlops import tracking
        from mlops.eval import tools

        tracking.configure()
        out: dict[str, dict[str, dict[str, Any]]] = {}
        for key in keys:
            spec = tools.load_spec(key)
            version = reg.get_mcp_server_version(spec.name, spec.version)
            out[key] = {}
            for t in version.tools or []:
                d = t.to_dict() if hasattr(t, "to_dict") else dict(t)
                out[key][d["name"]] = d.get("input_schema") or {}
        return out
    except Exception:  # noqa: BLE001 - the registry is optional for this check
        return None


def check(set_path: str | Path, registry: bool = True) -> list[Finding]:
    """Structural and consistency checks on a case set. Errors should block evaluation."""
    findings: list[Finding] = []
    try:
        cases = C.load_cases(set_path)
    except ValueError as e:
        return [Finding("error", "schema", str(e))]
    if not cases:
        return [Finding("error", "empty", f"{set_path}: no cases")]

    from mlops.eval import tools as T

    known_servers = set(T.all_keys())
    seen_inputs: dict[str, str] = {}
    dims: dict[str, int] = {}
    n_abstain = 0
    used_servers: set[str] = set()
    for c in cases:
        dims[c.dimension] = dims.get(c.dimension, 0) + 1
        key = _norm(c.input)
        if key in seen_inputs:
            findings.append(Finding("warn", "duplicate_input", f"same input as {seen_inputs[key]}", c.id))
        seen_inputs.setdefault(key, c.id)
        e = c.expected
        if e.abstain:
            n_abstain += 1
            if e.answer or e.answers:
                findings.append(Finding("warn", "abstain_with_answer", "abstain case also expects an answer", c.id))
        elif not (e.tools or e.answer or e.answers or e.arguments or e.allowed_tools is not None or e.forbidden_tools):
            findings.append(Finding("error", "unscoreable", "no expected tools, arguments, answer or abstention", c.id))
        if e.answer_match == "any_of" and not e.answers:
            findings.append(Finding("error", "answers_missing", "answer_match=any_of without answers", c.id))
        if e.answer_match != "any_of" and e.answers and not e.answer:
            findings.append(Finding("warn", "answers_ignored", "answers given but answer_match is not any_of", c.id))
        if e.answer_match == "regex" and e.answer:
            import re

            try:
                re.compile(e.answer)
            except re.error as err:
                findings.append(Finding("error", "bad_regex", f"answer is not a valid regex: {err}", c.id))
        for s in c.servers:
            used_servers.add(s)
            if s not in known_servers:
                findings.append(Finding("error", "unknown_server", f"server {s!r} has no spec in tools/mcp/", c.id))
        overlap = set(e.tools) & set(e.forbidden_tools)
        if overlap:
            findings.append(Finding("error", "contradiction", f"tools both expected and forbidden: {sorted(overlap)}", c.id))
        if e.allowed_tools is not None:
            stray = [t for t in e.tools if t not in e.allowed_tools]
            if stray:
                findings.append(Finding("error", "contradiction", f"expected tools not in allowed_tools: {stray}", c.id))
        for t in e.arguments:
            if t not in e.tools:
                findings.append(Finding("warn", "arguments_for_unexpected_tool", f"arguments for {t!r} but it is not in tools", c.id))
        if c.servers and not e.abstain and not (e.tools or e.arguments):
            findings.append(Finding("info", "no_tool_expectation", "names servers but expects no tool call", c.id))

    reg = _registered_tools(sorted(used_servers)) if registry and used_servers else None
    if registry and used_servers and reg is None:
        findings.append(Finding("warn", "registry", "could not read the MLflow MCP registry; tool names not checked"))
    if reg:
        for c in cases:
            available: dict[str, dict[str, Any]] = {}
            for s in c.servers:
                available.update(reg.get(s, {}))
            if not c.servers:
                continue
            e = c.expected
            for t in [*e.tools, *e.forbidden_tools, *(e.allowed_tools or []), *e.arguments]:
                if t not in available:
                    findings.append(Finding("error", "unknown_tool", f"tool {t!r} is not advertised by {c.servers}", c.id))
            for t, args in e.arguments.items():
                props = (available.get(t) or {}).get("properties") or {}
                for a in args:
                    if props and a not in props:
                        findings.append(Finding("error", "unknown_argument", f"{t} has no argument {a!r} (has {sorted(props)})", c.id))

    findings.append(Finding("info", "coverage", "dimensions: " + ", ".join(f"{k}={v}" for k, v in sorted(dims.items()))))
    findings.append(Finding("info", "coverage", f"abstention cases: {n_abstain}/{len(cases)}"))
    if n_abstain == 0:
        findings.append(Finding("warn", "coverage", "no abstention cases; the abstention scorer will measure nothing"))
    st = status(set_path)
    findings.append(Finding("info", "adjudication", f"accepted {st.n_accepted}, edited {st.n_edited}, flagged {st.n_flagged}, pending {st.n_pending}, rejected {st.n_rejected}; meta adjudicated={st.meta_adjudicated}"))
    if st.meta_adjudicated and not st.complete:
        findings.append(Finding("error", "adjudication", "meta.yaml says adjudicated but cases lack verdicts; run `mlops adjudicate finalise`"))
    return findings


def check_sft(path: str | Path) -> list[Finding]:
    """Checks for an SFT file: one {"messages": [...]} per line, roles sane, no duplicates."""
    findings: list[Finding] = []
    seen: dict[str, int] = {}
    n = 0
    with Path(path).open() as fh:
        for ln, line in enumerate(fh, 1):
            if not line.strip():
                continue
            n += 1
            try:
                doc = json.loads(line)
            except json.JSONDecodeError as e:
                findings.append(Finding("error", "json", f"line {ln}: {e}"))
                continue
            msgs = doc.get("messages")
            if not isinstance(msgs, list) or not msgs:
                findings.append(Finding("error", "messages", f"line {ln}: no messages list"))
                continue
            roles = [m.get("role") for m in msgs]
            if any(r not in ("system", "user", "assistant", "tool") for r in roles):
                findings.append(Finding("error", "roles", f"line {ln}: unknown role in {roles}"))
            if roles[-1] != "assistant":
                findings.append(Finding("warn", "roles", f"line {ln}: last turn is {roles[-1]!r}, not assistant (nothing to learn)"))
            if any(not str(m.get("content", "")).strip() for m in msgs if m.get("role") != "assistant" or not m.get("tool_calls")):
                findings.append(Finding("warn", "empty_content", f"line {ln}: a turn has empty content"))
            key = _norm(json.dumps(msgs, sort_keys=True))
            if key in seen:
                findings.append(Finding("warn", "duplicate", f"line {ln}: duplicate of line {seen[key]}"))
            seen.setdefault(key, ln)
    findings.append(Finding("info", "count", f"{n} examples"))
    return findings


def format_findings(findings: list[Finding]) -> str:
    lines = []
    for f in findings:
        where = f" [{f.case_id}]" if f.case_id else ""
        lines.append(f"{f.level:5} {f.check}{where}: {f.message}")
    errors = sum(1 for f in findings if f.level == "error")
    warns = sum(1 for f in findings if f.level == "warn")
    lines.append(f"{errors} error(s), {warns} warning(s)")
    return "\n".join(lines)


# --- cli ------------------------------------------------------------------------------------

def _cmd_check(a: argparse.Namespace) -> int:
    p = Path(a.set)
    findings = check_sft(p) if p.is_file() and p.suffix == ".jsonl" and p.name != C.CASES_FILE else check(p, registry=not a.no_registry)
    print(format_findings(findings))
    return 1 if any(f.level == "error" for f in findings) else 0


def _cmd_status(a: argparse.Namespace) -> int:
    st = status(a.set)
    print(json.dumps(st.as_dict(), indent=2))
    return 0


def _ids_or_remaining(a: argparse.Namespace) -> list[str]:
    if a.ids:
        return a.ids
    if getattr(a, "all_remaining", False):
        return status(a.set).pending_ids
    raise SystemExit("give case ids or --all-remaining")


def _cmd_verdict(kind: Verdict):
    def run(a: argparse.Namespace) -> int:
        st = apply_verdicts(a.set, [{"id": i, "verdict": kind} for i in _ids_or_remaining(a)], a.reviewer, a.note)
        print(f"{kind}: {len(a.ids) if a.ids else st.n_accepted} case(s); pending {st.n_pending}, flagged {st.n_flagged}, rejected {st.n_rejected}")
        return 0

    return run


def _cmd_apply(a: argparse.Namespace) -> int:
    verdicts = [json.loads(l) for l in Path(a.verdicts).read_text().splitlines() if l.strip()]
    st = apply_verdicts(a.set, verdicts, a.reviewer, a.note)
    print(json.dumps(st.as_dict(), indent=2))
    return 0


def _cmd_finalise(a: argparse.Namespace) -> int:
    st = finalise(a.set, a.reviewer)
    print(f"{a.set}: adjudicated=true ({st.n_cases} cases: {st.n_accepted} accepted, {st.n_edited} edited; {st.n_rejected} rejected)")
    print(f"Next: uv run dvc add {C.set_dir(a.set)} && git commit")
    return 0


def register(subparsers: argparse._SubParsersAction, name: str) -> None:
    p = subparsers.add_parser(name, help="check a case set and record human verdicts in it")
    sub = p.add_subparsers(dest="adjudicate_command", required=True)

    q = sub.add_parser("check", help="quality checks; exit 1 on errors. A train.jsonl gets the SFT checks")
    q.add_argument("set")
    q.add_argument("--no-registry", action="store_true", help="skip tool-name checks against MLflow's MCP registry")
    q.set_defaults(func=_cmd_check)

    q = sub.add_parser("status", help="verdict counts and pending ids as JSON")
    q.add_argument("set")
    q.set_defaults(func=_cmd_status)

    for kind, help_ in (("accept", "mark cases correct as written"), ("reject", "move cases to rejected.jsonl"), ("flag", "clear a verdict and leave a note")):
        q = sub.add_parser(kind, help=help_)
        q.add_argument("set")
        q.add_argument("ids", nargs="*")
        q.add_argument("--reviewer", required=True)
        q.add_argument("--note", default=None)
        if kind == "accept":
            q.add_argument("--all-remaining", action="store_true", help="accept every case without a verdict")
        q.set_defaults(func=_cmd_verdict(kind))

    q = sub.add_parser("apply", help="apply verdicts from a JSONL file: {id, verdict, note?, expected?, input?} per line")
    q.add_argument("set")
    q.add_argument("--verdicts", required=True)
    q.add_argument("--reviewer", required=True)
    q.add_argument("--note", default=None)
    q.set_defaults(func=_cmd_apply)

    q = sub.add_parser("finalise", help="set adjudicated: true in meta.yaml once every case has a verdict")
    q.add_argument("set")
    q.add_argument("--reviewer", required=True)
    q.set_defaults(func=_cmd_finalise)
