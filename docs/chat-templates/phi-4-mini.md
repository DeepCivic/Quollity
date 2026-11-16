# Phi-4-mini-instruct: tool-use chat template

Model: `runs/models/Phi-4-mini-instruct`. Summary and method: [README.md](README.md).

## Stock template

All 490 rows fail. In every row, all 13 tool definitions are missing, and rendering with and without
`tools` gives the same text. Every tool call is missing too: 261 `lookup_abn`, 402 `screen_subject`, 129
`search_names` and 55 `lookup_acn` calls.

**Cause.** This is the whole stock template:

```jinja
{% for message in messages %}{% if message['role'] == 'system' and 'tools' in message and message['tools'] is not none %}{{ '<|' + message['role'] + '|>' + message['content'] + '<|tool|>' + message['tools'] + '<|/tool|>' + '<|end|>' }}{% else %}{{ '<|' + message['role'] + '|>' + message['content'] + '<|end|>' }}{% endif %}{% endfor %}{% if add_generation_prompt %}{{ '<|assistant|>' }}{% else %}{{ eos_token }}{% endif %}
```

It reads tools only as a string field on the system message, never from `tools=`, and it renders only
each message's `content`. The upstream `tokenizer_config.json` on the Hub (`microsoft/Phi-4-mini-instruct`,
read 2026-11-15) holds a byte-identical template, and the repo has the same files as the local copy. So
there is no newer upstream template.

**What is documented.** The README section "Tool-enabled function-calling format" covers only the tool
list:

```
<|system|>You are a helpful assistant with some tools.<|tool|>[{"name": "get_weather_updates", "description": "...", "parameters": {"city": {"description": "...", "type": "str", "default": "London"}}}]<|/tool|><|end|><|user|>What is the weather like in Paris today?<|end|><|assistant|>
```

The tokenizer also has `<|tool_call|>`, `<|/tool_call|>` and `<|tool_response|>`, which are not special
tokens. No local file and no file in the upstream repo says how a call or a result should be laid out.

## Probe: what the model emits

To fill that gap, I loaded the model and let it generate. Settings: bf16 on CPU, greedy decoding,
`trust_remote_code=False`, memory capped by `ulimit -v` at 24 GB. The input was row 0's system and user
messages. The model loaded as `transformers.models.phi3.modeling_phi3.Phi3ForCausalLM`, the built-in
class, so the `modeling_phi3.py` bundled in the folder was not used (handoff gap 4).

**P1: tools as JSON Schema (the dataset's shape).** 4,149 prompt tokens, 37 s. The model echoed the
schema back. That is not a call:

```
'{\n  "name": "lookup_abn",\n  "parameters": {\n    "properties": {\n      "abn": "ABN 12340036043"\n    },\n    "title": "lookup_abnArguments",\n    "type": "object"\n  }\n}<|end|>'
```

**P2: tools in the README's shape** (`{name, description, parameters: {arg: {description, type}}}`).
2,438 prompt tokens, 19 s:

```
'[{"name": "lookup_abn", "parameters": {"abn": "ABN 12340036043", "source": "local"}}]<|end|>'
```

So the call is a plain JSON list of `{"name", "parameters"}` objects followed by `<|end|>`, with no
`<|tool_call|>` token. The model picked the right tool. Its arguments were wrong: it added an `ABN `
prefix and invented a `source` argument. That is one greedy sample, not a measurement.

**P3: the result turn.** After the P2 call, row 0's `lookup_abn` result was given in two layouts, and the
model generated 100 tokens for each (2,800 prompt tokens, 36 s each):

| Layout | Start of the answer |
| :--- | :--- |
| `<\|tool\|>{result}<\|end\|>`, which is how the stock template renders role `tool` | "The ABN 12340036043 belongs to THE CHAHOUD FAMILY TRUST, a Discretionary Trading Trust (DTT) with the entity name "Cafe Palazzo North Adelaide". The business is located in South Australia, postcode 5006…" |
| `<\|tool_response\|>{result}<\|end\|>` | "The ABN 12340036043 belongs to THE CHAHOUD FAMILY TRUST, a Discretionary Trading Trust (DTT) with the entity name "Cafe Palazzo North Adelaide". The business is located in South Australia, postcode 5006…" |

Both answers read the result correctly, so the probe cannot tell which layout Phi was trained on.
**I could not verify Phi's result format.** The template uses the stock layout so that it matches
inference with the stock template. Note that `<|tool|>` also opens the tool list on the system message,
so the same token has two roles.

## Custom template

This is a new template. Its three choices are the README for the tool list, the P2 output for calls, and
the stock template for results.

```jinja
{#- Phi-4-mini-instruct with tools. Stock renders `tools=` nowhere and a tool call as an empty turn.
    Tool list: README "Tool-enabled function-calling format" - system message, <|tool|>JSON<|/tool|>, each tool
    {name, description, parameters: {arg: {description, type}}} (flattened from JSON Schema).
    Call: the form the model itself emitted when probed on that prompt (2026-11-15): [{"name": ..., "parameters": {...}}].
    Result: stock's rendering of role "tool" (<|tool|>...<|end|>); undocumented, kept as stock for inference parity. -#}
{%- macro tool_list() -%}
[{%- for t in tools -%}{%- set f = t.function if t.function is defined else t -%}
{"name": {{ f.name | tojson }}, "description": {{ (f.description or "") | tojson }}, "parameters": {
{%- for k, v in ((f.parameters or {}).properties or {}).items() -%}
{{ k | tojson }}: {"description": {{ (v.description or "") | tojson }}, "type": {{ (v.type or "str") | tojson }}}{{ ", " if not loop.last }}
{%- endfor -%}}}{{ ", " if not loop.last }}
{%- endfor -%}]
{%- endmacro -%}
{%- if tools and messages[0].role != 'system' -%}{{ '<|system|><|tool|>' + tool_list() + '<|/tool|><|end|>' }}{%- endif -%}
{%- for message in messages -%}
{%- if message.role == 'system' -%}
{{ '<|system|>' + message.content }}{% if tools %}{{ '<|tool|>' + tool_list() + '<|/tool|>' }}{% endif %}{{ '<|end|>' }}
{%- elif message.role == 'assistant' -%}
{{ '<|assistant|>' }}{% generation %}
{%- if message.tool_calls -%}
{{ '[' }}{%- for tc in message.tool_calls -%}
{#- Training data gives OpenAI's {function: {name, arguments}}; Inspect's hf/ provider gives {function: name, arguments}. -#}
{%- set fn = tc.function if tc.function is mapping else {"name": tc.function, "arguments": tc.arguments} -%}
{{ {"name": fn.name, "parameters": fn.arguments} | tojson }}{{ ", " if not loop.last }}{%- endfor -%}{{ ']' }}
{%- else -%}{{ message.content }}{%- endif -%}
{{ '<|end|>' }}{% endgeneration %}
{%- else -%}
{{ '<|' + message.role + '|>' + message.content + '<|end|>' }}
{%- endif -%}
{%- endfor -%}
{%- if add_generation_prompt -%}{{ '<|assistant|>' }}{%- else -%}{{ eos_token }}{%- endif -%}
```

**This template matches the probe.** For row 0, the P2 prompt is an exact prefix of the training text
this template renders (checked: `True`). The model is trained on the prompt it was probed with.

## Results with the custom template

- Rows failing: **0 of 490**. Preflight: **`verified`**.
- The rendered tool list parses as JSON: 13 tools.
- Row 0 from the first assistant turn:

```
<|assistant|>[{"name": "lookup_abn", "parameters": {"abn": "12340036043"}}]<|end|><|tool|>{
  "found": true,
  "record": {
    "abn": "12340036043",
    ...
```

- Row 0: 3,763 tokens, 290 trained. The trained spans:

```
'[{"name": "lookup_abn", "parameters": {"abn": "12340036043"}}]<|end|>'
'[{"name": "screen_subject", "parameters": {"abn": "12340036043", "name": "THE CHAHOUD FAMILY TRUST"}}]<|end|>'
'Registration: ABN 12 340 036 043 is on the ABR. Name: THE CHAHOUD FAMILY TRUST; …'
```

- Rendered tokens over 490 rows: min 2,494, median 3,364, max 5,978, total 1,706,129.

## Measured 2026-11-15 (second pass)

Tokenizer-only unless stated. Scripts were run from the repo root with `.venv/bin/python`.

**Eval rendering (Inspect `hf/` provider, inspect-ai 0.3.286).** The provider passes tools as
`{name, description, parameters}` and an assistant call as `{function: "<name>", arguments: {...}}`.
The first version of this template read `tc.function.name` and crashed (`Undefined is not JSON
serializable`) on the eval's second turn, after the model's first call. The template above now accepts both
shapes. With it, row 0's first and second eval turns render byte-identical to the training text (tools
given without `submit`). Training renders are unchanged: 0 of 490 rows differ from the first version.

**Eval parsing.** The provider has no Phi parser. Its fallback (`parse_unknown_tool_calls`, regex
`\{.*?\}\}`) reads `[{"name": …, "parameters": {…}}]`, including two calls in one turn. It cuts short a call
whose arguments hold an object, so that call becomes a parse error. Six tool parameters are arrays
(`lookup_abns.abns`, `screen_batch.subjects`, `screen_subject.aliases` and others). None of the 873
trained calls would be cut short.

**Full-schema variant.** Same template, with the tool list's `parameters` emitted whole
(`{{ (f.parameters or {}) | tojson }}`) instead of flattened. It keeps `required`, enums and nested types.

| Over 490 rows | Flattened (above) | Full schema |
| :--- | :--- | :--- |
| Rows failing / preflight | 0 / `verified` | 0 / `verified` |
| Rendered tokens min / median / max | 2,494 / 3,364 / 5,978 | 4,205 / 5,075 / 7,689 |
| Epoch total | 1,706,129 | 2,544,519 |
| Row 0 trained / total | 290 / 3,763 | 290 / 5,474 |

Whether Phi calls better with the full schema is **not measured**. Only the flattened shape was probed.

**Tool-list size.** All 490 rows are task `assemble`. Across the set it calls 4 of the 13 tools offered:
`lookup_abn`, `lookup_acn`, `screen_subject`, `search_names`. 14 rows make no call.

| Tools shown | Flattened: epoch total (median) | Full schema: epoch total (median) |
| :--- | :--- | :--- |
| All 13 | 1,706,129 (3,364) | 2,544,519 (5,075) |
| The task's 4 | 1,098,039 (2,123) | 1,411,639 (2,763) |
| Only the row's own calls | 854,252 (1,665) | not measured |

The last row tells the model which tools the answer needs, and it gives the 14 no-call rows no tools. It is a
lower bound, not an option.

## Open

- **The flattened tool list loses schema detail.** `required`, `title`, enums and nested types are
  dropped. The other two models keep the full schema, so Phi trains with less information about each
  tool. The preflight does not detect this. A full-schema variant is built and measured above; it is not
  the template in use.
- **The call and result formats are inferred.** The call layout comes from one generation, and the result
  layout is unconfirmed. If Microsoft documents either one, this template should follow that instead.
- Where the model copy came from is still unrecorded (handoff gap 3).
