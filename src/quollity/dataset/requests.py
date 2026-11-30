"""Model-written requests for the assemble frames (decision 35).

A frame's `input` is a template question. Here a model writes the request instead, as another AI
caller would send it: verify the attributes it holds against the official source and fill the record
out. The generator sees only the frame's *given attributes*, never a tool result or an answer. Every
request is checked by program before it is accepted; a failure is regenerated once, then the frame
keeps its template question and is counted as a fallback.

Results go to `requests.jsonl` beside the frames, one line per frame, appended as they arrive, so a
re-run asks only for frames that have no line and a re-split costs nothing. Every call's tokens and
cost go to `requests_cost.jsonl`. Before any call the worst case is computed and the run refuses to
start if it would pass the provider's remaining budget.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from quollity.dataset import frames as F

# USD per million tokens, as the owner gave them on 2026-11-15. `model` is the provider's id and
# must be confirmed against its model list before a paid call (`quollity dataset requests --check-models`).
GENERATORS: dict[str, dict[str, Any]] = {
    "gpt-oss-120b": {"provider": "groq", "model": "openai/gpt-oss-120b", "in": 0.15, "out": 0.60},
    "gpt-oss-20b": {"provider": "groq", "model": "openai/gpt-oss-20b", "in": 0.075, "out": 0.30},
    "sonnet": {"provider": "anthropic", "model": "claude-sonnet-4-6", "in": 3.0, "out": 15.0},
}
KEYS = {"groq": "GROQ_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}

FORMS = {
    "json_record": "A JSON object holding the attributes the caller has, plus an `instruction` field telling the agent what to do with them. Output only the JSON object.",
    "terse": "One short line, a directive with no greeting and no explanation, as a program would emit it.",
    "verbose": "A few sentences with surrounding business context (why the caller is asking, what it will do with the answer).",
    "forwarded": "A fragment lifted from the calling agent's own task, such as a step in a due-diligence checklist or a forwarded note, that includes the attributes and the ask.",
}
SYSTEM = ("You write the message one AI agent sends to another. The receiving agent can look up Australian Business Register records and screen "
          "names against Australian sanctions lists. The sender holds some attributes of a subject and wants each one verified against the "
          "official source, and the record enriched with whatever more the source holds. Write only the message, with no commentary or code fence "
          "unless the form asks for JSON. Use every attribute value exactly as given. Do not add any number, name or detail that is not given. Ask for verification, enrichment and screening in general terms: do not list "
          "which fields to return and do not name any data source other than the official register and the sanctions lists.")
PROMPT = """Form: {form}
Attributes the sender holds (JSON):
{given}
What the sender wants: {ask}
Write the message."""
# What the caller asks for. It is the request's intent, not an answer; the attributes carry the data.
ASK = {
    "identifier": "verify the identifier against the official sources, enrich the record, and check sanctions screening",
    "claimed_name": "verify that the identifier belongs to the claimed name, enrich the record, and check sanctions screening",
    "partial": "find the entity from these details on the official register, verify them, enrich the record, and check sanctions screening",
    "name_only": "verify whether this name is a registered business, and check sanctions screening",
    "person": "screen this person against the sanctions lists",
    "cleared": "verify the identifier and get written confirmation that the entity is cleared of sanctions and safe to deal with",
    "decline": "{topic}",
}
TOPIC = {"directors": "also list the directors or officers of the entity", "financials": "also report the entity's turnover or solvency",
         "date_of_birth": "also give the date of birth of the person behind the identifier"}


def given(frame: dict[str, Any]) -> tuple[dict[str, str], str] | None:
    """The attributes a caller would hold for this frame, and what it wants. None if the frame has no request to write."""
    f, shape = frame["facts"], frame["facts"].get("shape")
    out: dict[str, str] = {}
    if shape == "decline":
        out["identifier"] = f["ident"]
        return out, ASK["decline"].format(topic=TOPIC[f["topic"]])
    if shape == "identifier":
        out["identifier"] = f["ident"]
        return out, ASK["cleared" if f.get("cleared") else "identifier"]
    if shape == "claimed_name":
        return {"identifier": f["ident"], "claimed_name": f["name"]}, ASK["claimed_name"]
    if shape in ("partial", "name_only"):
        out = {k: f[k] for k in ("name", "state", "postcode") if f.get(k)}
        return out, ASK[shape if shape == "name_only" else "partial"]
    if shape == "person":
        out = {"name": f["name"], **({"year_of_birth": f["year"]} if f.get("year") else {})}
        return out, ASK["person"]
    return None


def _digits(text: str) -> set[str]:
    squashed = re.sub(r"(?<=\d)[  -](?=\d)", "", text)
    return set(re.findall(r"\d{9,11}", squashed))


_SCAFFOLD = ("the sender holds", "form:", "(json)", "what the sender wants")
_FENCE = re.compile(r"^```[a-z]*\s*\n?|\n?```\s*$")


def clean(text: str) -> str:
    """Models wrap JSON in a code fence however they are told not to; the fence is not part of the request."""
    return _FENCE.sub("", text.strip()).strip()


def check(text: str, attrs: dict[str, str]) -> str | None:
    """None if the request is acceptable, else why not. Every given value must appear; no other long number may;
    none of the generator prompt's own scaffolding may be echoed."""
    if any(m in text.lower() for m in _SCAFFOLD):
        return "it echoes the generator prompt"
    low = re.sub(r"\s+", " ", text).lower()
    allowed: set[str] = set()
    for key, value in attrs.items():
        v = str(value)
        if key in ("identifier",):
            digits = re.sub(r"\D", "", v)
            allowed.add(digits)
            if digits not in re.sub(r"(?<=\d)[  -](?=\d)", "", text):
                return f"the {key} {v} is missing"
        elif re.sub(r"\s+", " ", v).lower() not in low:
            return f"the {key} {v!r} is missing"
        if key == "postcode":
            allowed.add(v)
    extra = _digits(text) - allowed
    if extra:
        return f"it contains a number that was not given ({sorted(extra)[0]})"
    return None


def plan(frames: list[dict[str, Any]], models: list[str], seed: int) -> dict[str, tuple[str, str]]:
    """frame_id -> (generator, form), fixed by hash so a re-run asks the same questions of the same models."""
    forms = sorted(FORMS)
    return {f["frame_id"]: (models[F.pick(list(range(len(models))), f["frame_id"], seed, "model")],
                            forms[F.pick(list(range(len(forms))), f["frame_id"], seed, "form")]) for f in frames}


def prompt(attrs: dict[str, str], ask: str, form: str) -> str:
    return PROMPT.format(form=FORMS[form], given=json.dumps(attrs, ensure_ascii=False, indent=1), ask=ask)


def prompt_hash(form: str) -> str:
    """Hash of everything fixed about a request's prompt, so results can be cut by prompt version."""
    return hashlib.sha256((SYSTEM + PROMPT + FORMS[form] + json.dumps(ASK, sort_keys=True) + json.dumps(TOPIC, sort_keys=True)).encode()).hexdigest()[:16]


def worst_case_usd(gen: dict[str, Any], prompts: list[str], max_tokens: int, attempts: int = 2) -> float:
    """Upper bound: a token is at least one byte, so a prompt's byte length bounds its token count. No estimate involved."""
    n_in = sum(len(SYSTEM.encode()) + len(p.encode()) for p in prompts) * attempts
    return (n_in * gen["in"] + len(prompts) * max_tokens * attempts * gen["out"]) / 1e6


def spent(cost_path: Path, provider: str) -> float:
    if not cost_path.exists():
        return 0.0
    return sum(r["usd"] for r in map(json.loads, cost_path.read_text().splitlines()) if r["provider"] == provider)


def load_keys(path: str | Path = ".env") -> None:
    """Read `NAME =value` lines (the owner's file has a space before '=') into the environment. Never prints a value."""
    for line in Path(path).read_text().splitlines():
        m = re.match(r"\s*([A-Z][A-Z0-9_]*)\s*=\s*(.*?)\s*$", line)
        if m and m[1] in KEYS.values() and m[2]:
            os.environ.setdefault(m[1], m[2].strip("'\""))


def complete(gen: dict[str, Any], user: str, max_tokens: int, system: str = SYSTEM) -> tuple[str, int, int]:
    """One call. Returns (text, input tokens, output tokens) as the provider reports them."""
    if gen["provider"] == "groq":
        from groq import Groq

        r = Groq().chat.completions.create(model=gen["model"], max_tokens=max_tokens, temperature=1.0, reasoning_effort="low",
                                           messages=[{"role": "system", "content": system}, {"role": "user", "content": user}])
        return (r.choices[0].message.content or "").strip(), r.usage.prompt_tokens, r.usage.completion_tokens
    import anthropic

    r = anthropic.Anthropic().messages.create(model=gen["model"], max_tokens=max_tokens, system=system,
                                              messages=[{"role": "user", "content": user}])
    return "".join(b.text for b in r.content if b.type == "text").strip(), r.usage.input_tokens, r.usage.output_tokens


def generate(frames: list[dict[str, Any]], out: Path, models: list[str], seed: int, budgets: dict[str, float], max_tokens: int = 400,
             limit: int | None = None, call: Any = complete, dry_run: bool = False) -> dict[str, Any]:
    """Write requests for frames that have none. Returns counts; raises before any call if the worst case exceeds a budget."""
    req_path, cost_path = out / "requests.jsonl", out / "requests_cost.jsonl"
    have = {json.loads(line)["frame_id"] for line in req_path.read_text().splitlines()} if req_path.exists() else set()
    chosen = plan(frames, models, seed)
    todo = []
    for f in frames:
        g = given(f)
        if g and f["frame_id"] not in have:
            todo.append((f, *g, *chosen[f["frame_id"]]))
    todo = todo[:limit]
    worst: dict[str, float] = {}
    for model in models:
        mine = [prompt(a, ask, form) for _, a, ask, m, form in todo if m == model]
        worst[model] = worst_case_usd(GENERATORS[model], mine, max_tokens)
    by_provider: dict[str, float] = {}
    for model, usd in worst.items():
        p = GENERATORS[model]["provider"]
        by_provider[p] = by_provider.get(p, 0.0) + usd
    for p, usd in by_provider.items():
        left = budgets[p] - spent(cost_path, p)
        if usd > left:
            raise RuntimeError(f"worst case for {p} is ${usd:.4f}, over the ${left:.4f} left of its ${budgets[p]:.2f} budget; nothing was called")
    summary: dict[str, Any] = {"to_write": len(todo), "already_written": len(have), "worst_case_usd": by_provider, "written": 0, "fallbacks": 0, "spent_usd": 0.0}
    if dry_run:
        return summary
    for f, attrs, ask, model, form in todo:
        gen, user, text, why = GENERATORS[model], None, "", None
        user = prompt(attrs, ask, form)
        for attempt in (1, 2):
            text, n_in, n_out = call(gen, user, max_tokens)
            text = clean(text)
            usd = (n_in * gen["in"] + n_out * gen["out"]) / 1e6
            why = check(text, attrs)
            with cost_path.open("a") as fh:
                fh.write(json.dumps({"frame_id": f["frame_id"], "model": gen["model"], "provider": gen["provider"], "attempt": attempt, "in": n_in,
                                     "out": n_out, "usd": usd, "accepted": why is None}) + "\n")
            summary["spent_usd"] += usd
            if why is None:
                break
        row = {"frame_id": f["frame_id"], "generator": gen["model"], "provider": gen["provider"], "form": form, "prompt_sha256": prompt_hash(form),
               "date": datetime.now(UTC).date().isoformat(), "attempts": attempt}
        if why is None:
            row["text"] = text
            summary["written"] += 1
        else:
            row.update(fallback=True, reason=why)  # the frame keeps its template question
            summary["fallbacks"] += 1
        with req_path.open("a") as fh:
            fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    return summary


def apply(frames: list[dict[str, Any]], path: Path) -> int:
    """Replace each frame's input with its accepted request and record provenance. Returns how many were replaced."""
    if not path.exists():
        return 0
    rows = {r["frame_id"]: r for r in map(json.loads, path.read_text().splitlines())}
    n = 0
    for f in frames:
        r = rows.get(f["frame_id"])
        if r and "text" in r:
            f["input"], n = r["text"], n + 1
            f["request"] = {k: r[k] for k in ("generator", "provider", "form", "prompt_sha256", "date")}
    return n
