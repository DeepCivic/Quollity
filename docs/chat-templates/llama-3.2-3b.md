# Llama-3.2-3B-Instruct: tool-use chat template

Template in the repo: `src/quollity/train/templates/llama-3.2-3b-tools.jinja` (the diff below, plus the 2026-11-16 changes in the README).

Model: `runs/models/Llama-3.2-3B-Instruct`. Summary and method: [README.md](README.md).

## Stock template

450 of 490 rows fail. The only problem is tool results: 847 of 873 tool turns. No call, argument or
final answer is lost.

**Cause.** The stock template contains this:

```jinja
{%- elif message.role == "tool" or message.role == "ipython" %}
    {{- "<|start_header_id|>ipython<|end_header_id|>\n\n" }}
    {%- if message.content is mapping or message.content is iterable %}
        {{- message.content | tojson }}
```

In Jinja a string is `iterable`, so a string result goes through `tojson` and comes out as a JSON string
literal. Row 0's `lookup_abn` result renders as:

```
<|start_header_id|>ipython<|end_header_id|>

"{\n  \"found\": true,\n  \"record\": {\n    \"abn\": \"12340036043\",\n    \"abn_formatted\": \"12 340 036 043\", ...
```

**Nothing is lost.** For all 873 tool turns, `json.loads` of the rendered result gives back the original
string exactly (873 match, 0 differ). The check fails because it looks for the result's first 60
characters as they were, and the quotes are now escaped (`\"`) and the newlines are a literal `\n`.

**Why 40 rows pass anyway.** In 26 tool turns, the result is a plain `Error executing tool lookup_…`
string. Its first 60 characters have nothing to escape, so they survive.

**Other constraint.** The template raises an error for an assistant turn with more than one tool call. No
row in `train.jsonl` has one (measured: 0).

## Custom template

The diff against the stock template from `tokenizer_config.json` is below. The last hunk only removes a
trailing blank line.

```diff
69c69,73
<         {{- '<|start_header_id|>' + message['role'] + '<|end_header_id|>\n\n'+ message['content'] | trim + '<|eot_id|>' }}
---
>         {%- if message.role == 'assistant' %}
>             {{- '<|start_header_id|>assistant<|end_header_id|>\n\n' }}{% generation %}{{- message['content'] | trim + '<|eot_id|>' }}{% endgeneration %}
>         {%- else %}
>             {{- '<|start_header_id|>' + message['role'] + '<|end_header_id|>\n\n'+ message['content'] | trim + '<|eot_id|>' }}
>         {%- endif %}
76c80
<         {{- '{"name": "' + tool_call.name + '", ' }}
---
>         {% generation %}{{- '{"name": "' + tool_call.name + '", ' }}
80c84
<         {{- "<|eot_id|>" }}
---
>         {{- "<|eot_id|>" }}{% endgeneration %}
83c87,89
<         {%- if message.content is mapping or message.content is iterable %}
---
>         {%- if message.content is string %}
>             {{- message.content }}
>         {%- elif message.content is mapping or message.content is iterable %}
94d99
<
```

- **Edit 1 (lines 83–89).** A string result is printed as it is. A dict or list still goes through
  `tojson`, as in stock.
- **Edits 2–3.** `{% generation %}` markers go around the assistant's text turns and its tool-call turns.
  The markers render nothing.

On row 0, everything except the `ipython` turns is byte-identical to the stock template's output.
**Inference must use this template too.** The stock template would show the model double-encoded results
that it never saw in training.

## Results with the custom template

- Rows failing: **0 of 490**. Preflight: **`verified`**.
- Row 0: 6,823 tokens, 290 trained. The trained spans:

```
'{"name": "lookup_abn", "parameters": {"abn": "12340036043"}}<|eot_id|>'
'{"name": "screen_subject", "parameters": {"abn": "12340036043", "name": "THE CHAHOUD FAMILY TRUST"}}<|eot_id|>'
'Registration: ABN 12 340 036 043 is on the ABR. Name: THE CHAHOUD FAMILY TRUST; entity type: Discretionary Trading Trust (DTT); …'
```

- Rendered tokens over 490 rows: min 5,533, median 6,415, max 9,060, total 3,199,953. With the stock
  template they are min 5,533, median 6,508, max 9,449, total 3.25M.

## Open

- The date is fixed in the repo template (see the README's "Changes since this page was written"); the stock one reads the clock.
- Where the model copy came from is still unrecorded (handoff gap 3).
