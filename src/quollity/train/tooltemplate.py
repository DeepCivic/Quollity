"""Check, before any training step, that a chat template keeps tool use.

TRL passes a dataset's `tools` column and its `tool_calls` and `role: tool` messages to the tokenizer's
chat template and trains on whatever text comes back. A template with no tool support does not fail: it
drops the tools list and renders a tool call as an empty assistant turn. On 2026-11-14,
HuggingFaceTB/SmolLM2-135M-Instruct (the model of the smoke fixture) did exactly that, so a tool-use run
on it would have trained on conversations with the tool calls removed and reported a healthy loss.

`preflight` renders every example that carries tool content and refuses a template that loses any of:
the tool definitions, a call's name and argument values, a tool result, the final answer.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

Render = Callable[[list[dict[str, Any]], list[dict[str, Any]] | None], str]


class ChatTemplateError(ValueError):
    """The chat template would silently drop part of a tool-use conversation."""


def tools_of(example: dict[str, Any]) -> list[dict[str, Any]] | None:
    t = example.get("tools")
    t = json.loads(t) if isinstance(t, str) else t
    return t or None


def has_tool_content(example: dict[str, Any]) -> bool:
    return bool(tools_of(example)) or any(m.get("role") == "tool" or m.get("tool_calls") for m in example.get("messages", []))


def _clean(m: dict[str, Any]) -> dict[str, Any]:
    # Arrow fills fields a row lacks with None; a template that tests `is defined` would then misread them.
    return {k: v for k, v in m.items() if v is not None}


def problems(render: Render, example: dict[str, Any]) -> list[str]:
    """What the rendered text lacks. Empty means every piece of the conversation is in it."""
    msgs = [_clean(m) for m in example["messages"]]
    tools = tools_of(example)
    text = render(msgs, tools)
    found: list[str] = []
    for t in tools or []:
        name = t.get("function", {}).get("name")
        if name and name not in text:
            found.append(f"tool definition {name!r} is not in the rendered text")
    if tools and render(msgs, None) == text:
        found.append("rendering with and without the tools list gives the same text: the template ignores `tools`")
    # The substring checks below cannot see a dropped call on their own: the call's name is also in the tools list
    # and the argument value is usually in the user's request. SmolLM3-3B's template passed them on 474 of 490
    # assemble-v1 examples while rendering every call as an empty turn (2026-11-15). Comparing renders can.
    if any(m.get("tool_calls") for m in msgs):
        stripped = [{k: v for k, v in m.items() if k != "tool_calls"} for m in msgs]
        if render(stripped, tools) == text:
            found.append("rendering with and without the assistant's tool_calls gives the same text: the template drops tool calls")
    for m in msgs:
        for call in m.get("tool_calls") or []:
            fn = call.get("function", {})
            if fn.get("name") and fn["name"] not in text:
                found.append(f"tool call {fn['name']!r} is not in the rendered text")
            for k, v in (fn.get("arguments") or {}).items():
                if str(v) not in text:
                    found.append(f"argument {k}={v!r} of call {fn.get('name')!r} is not in the rendered text")
        if m.get("role") == "tool" and (m.get("content") or "").strip()[:60] not in text:
            found.append(f"the result of {m.get('name', 'a tool')!r} is not in the rendered text")
    last = next((m for m in reversed(msgs) if m.get("role") == "assistant" and m.get("content")), None)
    if last and last["content"].strip()[:60] not in text:
        found.append("the final assistant answer is not in the rendered text")
    return found


def preflight(render: Render, examples: Any, limit: int = 5000, count_tokens: Callable[[str], int] | None = None,
              max_length: int | None = None) -> str:
    """'verified' if every tool-use example survives rendering, 'not_applicable' if none has tool content.

    Raises ChatTemplateError naming the first example and what was lost. With *count_tokens* and *max_length*
    it also refuses data that would be truncated: the tools list is rendered into every example (about 2.5k
    tokens for the abr server), TRL truncates from the end, and the end is the answer."""
    seen, longest = 0, (0, -1)
    for i, ex in enumerate(examples):
        if i >= limit:
            break
        if not has_tool_content(ex):
            continue
        seen += 1
        lost = problems(render, ex)
        if lost:
            raise ChatTemplateError(
                f"example {i}: the chat template drops tool-use content, so training would learn from a conversation without it: "
                + "; ".join(lost) + ". Use a model whose template supports tools, or set model.chat_template to one that does.")
        if count_tokens and max_length:
            n = count_tokens(render([_clean(m) for m in ex["messages"]], tools_of(ex)))
            longest = max(longest, (n, i))
    if longest[0] > (max_length or 1 << 62):
        raise ChatTemplateError(
            f"example {longest[1]} renders to {longest[0]} tokens but training.max_length is {max_length}: TRL would truncate "
            "the end of the sequence, which is the final answer. Raise max_length (or show the model fewer tools).")
    return "verified" if seen else "not_applicable"
