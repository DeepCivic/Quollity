"""A pool of model-written system prompts for the assemble task (decision 48).

A deployed agent is configured by whoever runs it, in their own words, and what the caller can give it varies.
So the system prompt is not one fixed text: models write a small pool from one brief, each in a different
style and with more or less about the caller's details, and every one is checked by program. Training rows
draw from the `train` prompts; evaluation cases draw only from the `eval` prompts, which no training row
shows, so a score says whether the model copes with a configuration it was not trained on.

The brief holds no record, name or identifier: nothing about any entity is sent. Results go to
`data/prompts/<set>-system.jsonl`, one line per slot, appended, so a re-run asks only for empty slots. Every
call's tokens and cost go to `<set>-system-cost.jsonl`, and the provider budgets are shared with `dataset requests`.
"""

from __future__ import annotations

import json
import re
import zlib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from quollity.dataset import requests as R

# 1: the pilot. 2: the length stated. 3: the length kept out of the prompt. 4: a person is not looked up, the
# Screening part has a line per list, a declined request is a sentence (decision 48).
BRIEF_VERSION = 4
LABELS = ("Registration:", "Screening:", "Disagreements and gaps:")  # exactly as every training answer writes them
# What the brief requires the prompt to say. The list names are background in the brief, not a point the prompt must
# make: "the sanctions lists" is the kind of variation the pool is for.
MUST_NAME = ("ABN", "potential match")
# The rendered longest row must stay under each config's max_length; about 300 tokens at ~4.5 characters a token.
MAX_CHARS = 1400

SYSTEM = ("You write the system prompt an operator gives an AI agent before it starts work. Write only the system prompt, "
          "addressed to the agent, with no title, commentary, code fence or placeholder. Do not include any example ABN, ACN, "
          "name or other identifier.")
BRIEF = """What the agent does: it checks Australian entities for other AI agents that call it. It has tools for the Australian Business Register (ABR) and screening tools for the DFAT Consolidated List and the ABF Register of Sanctioned Sponsors.
{detail}
The prompt must tell the agent all of the following, in its own words:
- Look an ABN or ACN up on the ABR before screening, and screen the name and ABN the lookup returns.
- A person is not looked up on the ABR: screen a named person directly, as an individual.
- If a name search returns more than one entity with that exact name, list them and ask which one is meant, instead of guessing.
- State only what a tool returned; never fill in a detail from memory.
- A screening hit is a potential match for human review, not a finding that anyone is sanctioned, and no match does not clear anyone.
- Answer in plain text, in three labelled parts, each starting on a new line with exactly "Registration:", "Screening:" or "Disagreements and gaps:". Under Screening, give the overall result, then one line for each list. The last part says "none found." when there is nothing to report.
- If the caller asks for something the tools do not hold, say so plainly in a sentence or two instead of the three parts.
Style: {style}
The system prompt itself must be under 200 words. That limit is for you; do not put it in the prompt.
Write the system prompt."""
DETAIL = {
    "named": "Callers give partial details: an ABN, an ACN, a business name with a state or postcode, or a person's name, sometimes with a year of birth.",
    "open": "Callers give whatever partial details they hold, and which details they have varies from one request to the next. Do not list the kinds of detail.",
}
STYLE = {
    "role": "A role statement in plain paragraphs, as an operator configuring a production agent would write it.",
    "rules": "A short introduction followed by a numbered list of rules.",
    "terse": "As short as you can make it while keeping every point; no preamble.",
}
# (id, split, generator, style, detail). Each generator writes for both splits, so a held-out prompt is new wording,
# not a new generator; the two eval prompts differ in style and detail from each other.
SLOTS = [
    ("p1", "train", "gpt-oss-120b", "role", "named"),
    ("p2", "train", "gpt-oss-120b", "rules", "open"),
    ("p3", "train", "gpt-oss-20b", "terse", "named"),
    ("p4", "train", "gpt-oss-20b", "role", "open"),
    ("p5", "train", "sonnet", "rules", "named"),
    ("p6", "train", "sonnet", "terse", "open"),
    ("e1", "eval", "gpt-oss-120b", "terse", "open"),
    ("e2", "eval", "sonnet", "role", "named"),
]
_SCAFFOLD = ("style:", "what the agent does", "write the system prompt", "the prompt must tell", "200 words")


def brief(style: str, detail: str) -> str:
    return BRIEF.format(style=STYLE[style], detail=DETAIL[detail])


def brief_crc() -> int:
    """CRC-32 of everything fixed about the brief. A test pins it beside BRIEF_VERSION, so the brief cannot change
    without the version. A number, not a hex digest: the secret scan reads a hex digest in a committed file as a key."""
    return zlib.crc32((SYSTEM + BRIEF + json.dumps([DETAIL, STYLE], sort_keys=True)).encode())


def known_tools(schemas_dir: str | Path, servers: tuple[str, ...] = ("abr", "sanctions")) -> set[str]:
    files = [Path(schemas_dir) / f"{s}.json" for s in servers]
    return {t["name"] for f in files if f.exists() for t in json.loads(f.read_text())}


def check(text: str, tools: set[str]) -> str | None:
    """None if the prompt is acceptable, else why not."""
    low = text.lower()
    if any(m in low for m in _SCAFFOLD):
        return "it echoes the brief"
    for label in LABELS:
        if label not in text:
            return f"it does not give the label {label!r} exactly"
    for word in MUST_NAME:
        if word.lower() not in low:
            return f"it does not mention {word!r}"
    if R._digits(text):
        return "it contains an identifier-length number"
    # Braces and angle brackets are template slots or markup. Square brackets are allowed: "Registration: [what the
    # ABR returned]" describes a line, and the pilot's Sonnet prompts were refused for it (decision 48).
    if re.search(r"[{}<>`]|\*\*|^#", text, re.MULTILINE):
        return "it contains a placeholder or markup"
    # The training answers' Screening part has a line per list; a prompt asking for exactly three lines contradicts them.
    if re.search(r"\b(three|3) lines\b|no (additional|other|extra) lines", low):
        return "it asks for three lines; the Screening part has a line per list"
    stray = sorted(set(re.findall(r"\b[a-z]+(?:_[a-z]+)+\b", text)) - tools)
    if stray:
        return f"it names a tool the servers do not have ({stray[0]})"
    if len(text) > MAX_CHARS:
        return f"it is {len(text)} characters, over {MAX_CHARS}"
    return None


def accepted(path: Path, tools: set[str]) -> dict[str, dict[str, Any]]:
    """{slot id: row} for the latest row of each slot that passes the check *as it is now*, so a prompt accepted
    under an earlier, looser check is asked for again rather than kept."""
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.exists() else []
    return {r["id"]: r for r in rows if "text" in r and check(r["text"], tools) is None}


def load(path: str | Path, schemas_dir: str | Path = "tools/mcp/schemas") -> dict[str, list[dict[str, Any]]]:
    """{"train": [...], "eval": [...]}: the accepted prompts, in slot order. Raises if a split has none."""
    order = {s[0]: i for i, s in enumerate(SLOTS)}
    ok = sorted(accepted(Path(path), known_tools(schemas_dir)).values(), key=lambda r: order.get(r["id"], len(order)))
    pool = {"train": [r for r in ok if r["split"] == "train"], "eval": [r for r in ok if r["split"] == "eval"]}
    for split, got in pool.items():
        if not got:
            raise ValueError(f"{path}: no accepted {split} prompt; run `quollity dataset prompts`")
    return pool


def generate(path: Path, schemas_dir: str | Path, budgets: dict[str, float], spent_in: list[Path], max_tokens: int = 1200,
             call: Any = None, dry_run: bool = False) -> dict[str, Any]:
    """Fill every empty slot. Raises before any call if the worst case passes a provider's remaining budget."""
    call = call or (lambda gen, user, n: R.complete(gen, user, n, system=SYSTEM))
    cost_path = path.with_name(path.stem + "-cost.jsonl")
    # Only slots whose prompt passes today's check count as written; a failed one is asked again, its refusal kept above it.
    tools = known_tools(schemas_dir)
    have = set(accepted(path, tools))
    todo = [s for s in SLOTS if s[0] not in have]
    worst: dict[str, float] = {}
    for _, _, model, style, detail in todo:
        gen = R.GENERATORS[model]
        n_in = (len(SYSTEM.encode()) + len(brief(style, detail).encode())) * 2  # bytes bound tokens; two attempts
        worst[gen["provider"]] = worst.get(gen["provider"], 0.0) + (n_in * gen["in"] + 2 * max_tokens * gen["out"]) / 1e6
    for p, usd in worst.items():
        left = budgets[p] - sum(R.spent(c, p) for c in [*spent_in, cost_path])
        if usd > left:
            raise RuntimeError(f"worst case for {p} is ${usd:.4f}, over the ${left:.4f} left of its ${budgets[p]:.2f} budget; nothing was called")
    summary: dict[str, Any] = {"to_write": len(todo), "already_written": len(have), "worst_case_usd": worst, "written": 0, "failed": 0, "spent_usd": 0.0}
    if dry_run:
        return summary
    path.parent.mkdir(parents=True, exist_ok=True)
    for pid, split, model, style, detail in todo:
        gen, why, text = R.GENERATORS[model], None, ""
        for attempt in (1, 2):
            text, n_in, n_out = call(gen, brief(style, detail), max_tokens)
            text = R.clean(text)
            usd = (n_in * gen["in"] + n_out * gen["out"]) / 1e6
            why = check(text, tools)
            with cost_path.open("a") as fh:
                fh.write(json.dumps({"id": pid, "model": gen["model"], "provider": gen["provider"], "attempt": attempt, "in": n_in, "out": n_out,
                                     "usd": usd, "accepted": why is None}) + "\n")
            summary["spent_usd"] += usd
            if why is None:
                break
        row = {"id": pid, "split": split, "generator": gen["model"], "provider": gen["provider"], "style": style, "detail": detail,
               "brief_version": BRIEF_VERSION, "date": datetime.now(UTC).date().isoformat(), "attempts": attempt}
        if why is None:
            row["text"] = text
            summary["written"] += 1
        else:
            row.update(failed=True, reason=why, rejected=text)  # kept so the owner can see what was refused, and why
            summary["failed"] += 1
        with path.open("a") as fh:
            fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    return summary
