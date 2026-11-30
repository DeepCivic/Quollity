# SmolLM3-3B: tool-use chat template

Template in the repo: `src/quollity/train/templates/smollm3-3b-tools.jinja` (the diff below, plus the 2026-11-16 changes in the README).

Model: `runs/models/SmolLM3-3B`, using the folder's own `chat_template.jinja`. Summary and method:
[README.md](README.md).

## Stock template

476 of 490 rows fail: every row that has a tool call. On all 476, rendering with and without the
assistant's `tool_calls` gives the same text. In 16 of them, an `abn` or `acn` argument value is also
missing from the text. Presumably the value appears only in the dropped call, but I did not check that.
The 14 rows that pass have no calls.

**Cause.** SmolLM3 does support tools, but not through structured `tool_calls`. The stock template renders
`tools=` into the system message and then tells the model how to call them:

```
For each function call, return a json object with function name and arguments within <tool_call></tool_call> XML tags:
<tool_call>
{"name": <function-name>, "arguments": <args-json-object>}
</tool_call>
```

When it renders an assistant message, though, it reads only `content`. A message that has only
`tool_calls` becomes an empty turn. The README describes the same format (`xml_tools`, "called as JSON
blobs within XML tags"). The stock template sends tool results back as a `user` turn.

**A second problem: thinking mode.** By default the template is in `/think` mode. Our data has no
reasoning traces, so training in `/think` mode would teach the model to answer without thinking while
thinking is switched on. The README says thinking can be switched off with `/no_think` or
`enable_thinking`.

## Custom template

The diff against `runs/models/SmolLM3-3B/chat_template.jinja`:

```diff
3c3
< {%- set enable_thinking = true -%}
---
> {%- set enable_thinking = false -%}
80c80
<             {{ "<|im_start|>assistant\n" + "<think>\n\n</think>\n" + content.lstrip("\n") + "<|im_end|>\n" }}
---
>             {{ "<|im_start|>assistant\n" + "<think>\n\n</think>\n" + content.lstrip("\n") }}{%- for tc in message.tool_calls or [] -%}{{ "<tool_call>\n" + ({"name": tc.function.name, "arguments": tc.function.arguments} | tojson) + "\n</tool_call>" }}{%- endfor -%}{{ "<|im_end|>\n" }}
```

- **Edit 1.** Default to `/no_think`. A `/think` in the system message still switches thinking back on, as
  in stock.
- **Edit 2.** Each `tool_calls` entry is written in the format quoted above. Only the `/no_think` branch is
  edited, because the `/think` branch is unused while edit 1 holds.

The stock template already wraps assistant turns in `{% generation %}`, so no markers were added.

## Results with the custom template

- Rows failing: **0 of 490**. Preflight: **`verified`**.
- Row 0 from the first assistant turn:

```
<|im_start|>assistant
<think>

</think>
<tool_call>
{"name": "lookup_abn", "arguments": {"abn": "12340036043"}}
</tool_call><|im_end|>
<|im_start|>user
{
  "found": true,
  "record": {
    "abn": "12340036043",
    ...
```

- Row 0: 5,752 tokens, 320 trained. The trained spans:

```
'<|im_start|>assistant\n<think>\n\n</think>\n<tool_call>\n{"name": "lookup_abn", "arguments": {"abn": "12340036043"}}\n</tool_call><|im_end|>\n'
'<|im_start|>assistant\n<think>\n\n</think>\n<tool_call>\n{"name": "screen_subject", "arguments": {"abn": "12340036043", "name": "THE CHAHOUD FAMILY TRUST"}}\n</tool_call><|im_end|>\n'
'<|im_start|>assistant\n<think>\n\n</think>\nRegistration: ABN 12 340 036 043 is on the ABR. Name: THE CHAHOUD FAMILY TRUST; …'
```

  The assistant header and the empty think block are trained too, because the stock markers sit outside
  them.
- Rendered tokens over 490 rows: min 4,450, median 5,344, max 7,995, total 2,674,521.

## Open

- The template renders tools with `tool | string`, which is Python's text form of a dict (single quotes),
  not JSON. It is kept because the stock template does the same at inference.
- Tool results come back as a `user` turn, so the model cannot tell a result from a user message. That is
  the stock design, and it is kept for the same reason.
- The date is fixed in the repo template (see the README's "Changes since this page was written"); the stock one reads the clock.
- Where the model copy came from is still unrecorded (handoff gap 3).
