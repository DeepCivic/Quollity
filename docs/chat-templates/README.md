# Chat templates for tool-use training: evidence, 2026-11-15

This is the evidence for the chat templates that make the three target models train on tool calls. It
records what each stock template does to an `assemble-v1` conversation, what we changed, and what the
preflight said before and after.

The three templates are in `src/quollity/train/templates/` (since 2026-11-16, decision 37). Each page gives the
template as a diff against stock, or in full. The page's diff is what was measured on 2026-11-15; the file in
the repo adds two changes made on 2026-11-16, listed under "Changes since this page was written" below.

| Model | Page |
| :--- | :--- |
| `runs/models/Llama-3.2-3B-Instruct` | [llama-3.2-3b.md](llama-3.2-3b.md) |
| `runs/models/SmolLM3-3B` | [smollm3-3b.md](smollm3-3b.md) |
| `runs/models/Phi-4-mini-instruct` | [phi-4-mini.md](phi-4-mini.md) |

## Inputs

| | |
| :--- | :--- |
| Data | `data/datasets/assemble-v1/train.jsonl`: 490 rows, 873 tool turns, sha256 `9ac82ec9921dd6a6954497fbec3412abe13432c83be00edff61d3dc7c734120c` |
| Check | `src/quollity/train/tooltemplate.py` at `f908a9f` plus the working-tree change that compares renders with and without `tool_calls`. The check was not changed to get any result here |
| Library | transformers 5.22.1 |
| Models | Local copies in `runs/models/`. No commit SHA is on disk; where they came from is still open (handoff gap 3) |

## Results

Every count covers all 490 rows. A failing row is one where `tooltemplate.problems` reports anything.

| | Llama-3.2-3B | SmolLM3-3B | Phi-4-mini |
| :--- | :--- | :--- | :--- |
| Stock template: rows failing | 450 | 476 | 490 |
| Stock template: what is lost | Tool results are JSON-encoded a second time (nothing is lost; see the page) | Every tool call: each call becomes an empty assistant turn | The tools list (`tools=` is ignored) and every tool call |
| Edits to make it work | 1, plus `{% generation %}` markers | 2 (the stock template already has markers) | New template |
| Where the format comes from | Meta's own template | SmolLM3's own template text and README | README (tool list); a generation probe of the model (call); stock template (result) |
| Custom template: rows failing | 0 | 0 | 0 |
| Preflight | `verified` | `verified` | `verified` |
| Row 0 tokens trained / total | 290 / 6,823 | 320 / 5,752 | 290 / 3,763 |
| Rendered tokens, min / median / max | 5,533 / 6,415 / 9,060 | 4,450 / 5,344 / 7,995 | 2,494 / 3,364 / 5,978 |
| Epoch total, rendered tokens | 3,199,953 | 2,674,521 | 1,706,129 |

On row 0, the trained tokens of all three models are the same three spans: the `lookup_abn` call, the
`screen_subject` call and the final answer. SmolLM3's spans also include the assistant header and an empty
`<think></think>`, because that is where its stock markers sit. The masks come from the tokenizer's
`return_assistant_tokens_mask`, which is what TRL's `assistant_only_loss` reads. They have not yet been
checked inside a TRL training step.

## What the numbers don't show

- **The models do not see the same tool list.** Phi's template flattens each JSON Schema to the README's
  `{arg: {description, type}}` shape, which drops `required`, `title` and nested detail. That is part of
  why Phi has the fewest tokens. Phi's vocabulary is also larger. The preflight checks only that tool names
  survive, so it does not see this loss.
- **The formats are not equally well sourced.** Llama's and SmolLM3's come from the vendor. Phi's call
  format comes from one greedy generation, and its result format could not be confirmed (see its page).
- **The rendered date changed from day to day.** The stock Llama and SmolLM3 templates stamp `Today Date` from
  the clock. Fixed on 2026-11-16: the repo templates use a constant date (Llama `26 Jul 2024`, Meta's own
  fallback; SmolLM3 `01 July 2025`).
- **Not measured:** how any model performs before or after training. These are format checks only.

## Changes since this page was written (2026-11-16)

1. **Fixed date**, as above. Token counts did not move: min / median / max and epoch totals for SmolLM3 and
   Llama are the same as in the table (4,450 / 5,344 / 7,995 and 5,533 / 6,415 / 9,060), because a date has the
   same length on every day the stock template could have run.
2. **Both call shapes and both tool shapes.** Training hands the template `{function: {name, arguments}}` calls
   and `{type, function: {...}}` tools. Inspect's `hf/` provider hands it `{function: "<name>", arguments}` calls
   and flat `{name, description, parameters}` tools. Without a change, SmolLM3 and Llama crashed on the first
   shape and showed the model a different tool list in eval than in training. Both templates now accept both and
   rewrite tools to the training shape. Checked on all 490 rows: each conversation renders identically in both
   shapes, and each of the 1,363 assistant-turn prompts the eval would build is an exact prefix of the training
   text. Phi passed the same check unchanged.
3. **The calls parse back.** The text each template trains the model to emit, for each of the 873 calls in the
   data, comes back through `HFHandler(...).parse_assistant_response` as the same name and arguments (873 of
   873 for SmolLM3 and for Llama; SmolLM3 goes through the fallback parser's `<tool_call>` branch, Llama through
   its own). Nothing needed fixing. The parser is chosen by the model's path: a path containing `llama` uses the
   Llama parser, and anything else the fallback, which reads all three formats.

## Reproduce

Save a template from the model's page as `<file>.jinja`, then run this from the repo root:

```python
import json
from transformers import AutoTokenizer
from quollity.train.tooltemplate import preflight, problems, _clean, tools_of

tok = AutoTokenizer.from_pretrained("runs/models/<model>")
tok.chat_template = open("<file>.jinja").read()   # leave this line out to test the stock template
render = lambda m, t: tok.apply_chat_template(m, tools=t, tokenize=False)
rows = [json.loads(l) for l in open("data/datasets/assemble-v1/train.jsonl")]

print("rows failing:", sum(bool(problems(render, r)) for r in rows))
print("preflight:", preflight(render, rows))      # raises ChatTemplateError on the first failing row

# masking on one row: print the trained spans
r = rows[0]; msgs = [_clean(m) for m in r["messages"]]
d = tok.apply_chat_template(msgs, tools=tools_of(r), tokenize=True, return_dict=True, return_assistant_tokens_mask=True)
spans, cur = [], []
for i, m in zip(d["input_ids"], d["assistant_masks"]):
    if m: cur.append(i)
    elif cur: spans.append(cur); cur = []
if cur: spans.append(cur)
for s in spans: print(repr(tok.decode(s)))
```

This loads only tokenizers, so no model weights. Use `.venv/bin/python`; system `python3` is broken on this host.
