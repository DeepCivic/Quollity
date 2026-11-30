# Handoff: finish the assemble training data (request generation and compact answers)

Written 2026-11-15 for the next thread. Read `AGENTS.md` and decisions 33 and 34 in
`docs/decisions.yaml` first. This file says what exists, what the owner has now asked for, and
what is left to build. Nothing described here is committed.

## The task the model is trained for

One small model operates two tool servers, abr-au (ABR lookups) and sanctions-au (DFAT and ABF
screening). It turns partial details into one answer covering:

1. Registration: on the ABR or not, and if so status, name, entity type, ACN, GST, state, postcode.
2. Screening: whether the DFAT list or the ABF register holds a potential match.
3. Where the two disagree or are thin (conflicting ABN, cancelled ABN, screening not run for lack of a name).
4. Not found, or partial details, when that is what the data shows. Never filled in from general knowledge.

## What the owner asked for on 2026-11-15 (the new requirements)

In the owner's words: every prompt the agent receives "should include some form of 'here is an
attribute, I need you to verify it against official sources / enrich the record if the data has
more information'". Three things follow.

- **The caller is nearly always another AI.** Requests are to be written by a mix of models,
  "because models handle this differently". The current template questions read like a person
  typing ("Who is ABN ..., and are they on a sanctions list?") and must be replaced.
- **The request is verify-and-enrich.** The caller hands over one or more attributes it holds and
  wants each checked against the official source, and the record filled out where the source has more.
- **The trained model must answer token-efficiently.** This is the key requirement. The current
  answers are prose with repeated boilerplate.

## What exists now

| Thing | Where | State |
| :--- | :--- | :--- |
| Assemble task (frames, two-pass planning, answers) | `src/quollity/dataset/assemble.py` | Built, 6 tests in `tests/test_dataset_assemble.py` |
| Draft set | `data/datasets/assemble-v1/` | 490 training conversations, 159 eval cases, 9 held back, audit passes. Not read by a person |
| Pinned tool results | `data/datasets/assemble-v1/observations/` | 1,190 calls, 0 transport errors, made 2026-11-15 |
| Generation brief | `data/prompts/assemble-v1.md` | Draft; has produced no set and is off the critical path |

The set was built with these commands (`R` is `/run/media/toothy/DeepCivic_1/datasets/entity_register`,
`D` is `data/datasets/assemble-v1`). A re-split needs no new tool calls.

```sh
uv run quollity dataset derive --assemble --snapshot $R/snapshots/2026-11-14 \
    --sample $R/samples/2026-11-14/sample-n500-f30-s1.parquet --out $D --per-task 50 --seed 0
uv run quollity register verify --calls $D/calls.jsonl --intake $D/observations
uv run quollity dataset derive --assemble ... --observations $D/observations   # same arguments; plans the screening calls
uv run quollity register verify --calls $D/calls.jsonl --intake $D/observations
uv run quollity dataset split --out $D --observations $D/observations --eval-fraction 0.25 --seed 0
uv run quollity dataset audit --out $D
```

Each frame in `frames.jsonl` has an `input` (the template question), `facts` (the partial details the
question may reveal), `calls`, and a `kind`. The kinds and their counts are in decision 34 and `meta.yaml`.

## What to build

### 1. Requests written by models, grounded in the frame

Add a step between `derive` and `split` that replaces each frame's `input` with a request written
by a model. The model writes only the request. Tool calls, tool results and answers stay as they
are: pinned and derived.

- **Give the generator only the frame's given attributes** (the ABN, ACN, name, state, postcode,
  person name, birth year, claimed name) and a style to write in. It must not see the answer.
- **Check every request by program before accepting it.** Each given attribute value must appear
  in the text. No other 9-to-11-digit number may appear. A request that fails is regenerated once,
  then the frame falls back to its template question and is counted.
- **Vary the form on purpose.** An AI caller sends a JSON record with an instruction, a terse
  one-line directive, a verbose message with surrounding context, or a forwarded fragment of its
  own task. Ask for these explicitly and record which one each request is.
- **Record provenance per request**: generator model, prompt hash, form, date. Keep it in the frame
  and carry it into `cases.jsonl` metadata and the training row, so results can be cut by generator.
- **Keep generated requests in a file beside the frames** (for example `requests.jsonl`, keyed by
  frame id) so a re-split is free and the paid calls are never repeated by accident.
- **Split rule.** The entity-family split stays. Decide with the owner whether one generator model
  is held out of training and used only in eval, which would measure whether the tuned model copes
  with a caller it has not seen. My recommendation is yes, hold out one.

### 2. Verify-and-enrich as the frame, not only as wording

Today a frame gives an identifier or a name and asks for the whole view. The owner's framing adds
claimed attributes that may be wrong. Only one kind does this now (`claimed_name`). Add frames
where the caller's record carries a status, state, postcode, entity type, ACN or GST flag that the
ABR contradicts, built by altering one attribute of a real pinned record (the register sample
already does this for names). The answer then says, per given attribute, confirmed or differs with
the official value, and adds the fields the caller did not have. These need no new tool calls for
entities already pinned.

### 3. A compact answer format

Replace the three prose lines in `assemble._answer` and its helpers. The reader is a program or
another model, so fixed keys beat sentences. Do this in order:

1. Draft two or three candidate formats (for example minified JSON with fixed keys, and
   `key: value` lines) that carry the same fields as `metadata.record` plus the per-attribute
   verdicts from part 2.
2. **Measure** each with the tokenizers of the three target models (SmolLM3 3B, Llama 3.2 3B
   Instruct, Phi-4-mini) over the whole set. The owner rejects estimated token counts; report
   measured numbers or say not measured. Llama 3.2 is gated and needs the owner's Hugging Face access.
3. Put the options and the numbers to the owner and let them choose.

Whatever is chosen must still say: potential match "for human review" and never "is sanctioned";
that no match does not clear a subject (once, briefly, or as a fixed field); and "not found" or
"not run" where that is the truth. Update `_answer_expect` and the tests with the format, and bump
`TEMPLATES_VERSION`.

### 4. Gaps already found in the draft set

Settled with the owner on 2026-11-18 (branch `assemble-v1-gaps`). Status, then the original note:

| Gap | Outcome |
| :--- | :--- |
| System prompt | A generator-written pool, 5 prompts for training and 2 held out for eval (decisions 48, 49). The eval had also been showing react()'s own prompt; fixed |
| Tool list size | Kept at all 13 (decision 36 stands). Re-measured: 2,307 / 5,316 / 4,216 tokens per row for Phi / Llama / SmolLM3 |
| Thin strata | Flagged in meta.yaml `thin_strata` (decision 50); a larger sample is the owner's to run |
| Field-level scorer | `field_accuracy` 1 (decision 46) |
| Argument strictness | ABN/ACN compared on digits, `argument_construction` 2 (decision 47) |
| Training config | Already done: `assistant_only_loss: true` in all three configs |

The original notes, as reported:

- **System prompt.** `build.SYSTEM_PROMPT` is the generic prompt shared with the eval task (a test
  keeps the two equal). It does not state the task or the answer format, so an untuned baseline
  cannot produce the format. State both, in both places.
- **Tool list size.** All 13 tool definitions are rendered into every example: 14,997 characters,
  against a median of 3,243 for the messages. Tokens not measured. Showing only the tools the task
  uses is the cheapest saving and also serves the token-efficiency goal. It changes what the model
  sees at inference, so it is the owner's decision.
- **Thin strata.** 11 training conversations end in "which of these?", 1 has an `incomplete`
  screening, and conflicting-ABN matches occur only by chance. A larger `register sample` is the
  owner's to run; the register repository is not ours to manage.
- **Field-level scorer.** Every case has `metadata.record`, and no scorer reads it. Decision 33
  requires one, and it should count a stated field with no tool-result source as wrong.
- **Argument strictness.** Cases expect bare digits for `lookup_abn`; the tool accepts any format.
- **Training config.** Set `assistant_only_loss: true`. SmolLM3's template was measured on
  2026-11-14 to drop assistant tool calls, so the trainer's preflight will likely refuse it without
  a custom template.

## Generation models, keys and budget

| Provider | Model | Price per million tokens (owner's figures) | Budget |
| :--- | :--- | :--- | ---: |
| Groq | `openai/gpt-oss-120b` | $0.15 in, $0.60 out | $10 shared |
| Groq | `openai/gpt-oss-20b` | $0.075 in, $0.30 out | |
| Groq | `canopylabs/orpheus-v1-english` | $22.00 per million characters | |
| Anthropic | Sonnet 4.6 | $3 in, $15 out | $5 |

- **Orpheus is a text-to-speech model.** It cannot write requests. Do not call it unless the owner
  says what it is for; ask.
- **Model ids are as the owner gave them and are not confirmed.** Confirm each against the
  provider's model list before the first paid call. For the Anthropic id, load the `claude-api`
  skill rather than guessing.
- **The key file is named `env.`, not `.env`**, at the repository root. It was not ignored by git;
  `.gitignore` now lists both names. Its lines have a space before `=`, which some loaders reject:
  test the loader, and never print a value. Never write a key into the repo, a log or a run record.
- **No provider package is installed.** `groq`, `openai` and `anthropic` are all absent from
  `.venv`; `quollity generate` calls models through Inspect's `get_model`, which needs them. Adding a
  dependency is an ask-first item in `AGENTS.md`. Ask once, with exact pinned versions.
- **Budget control.** Before any batch, compute the worst-case cost from the request count, a
  measured prompt size and a `max_tokens` cap, print it, and refuse to start if it would pass the
  remaining budget. Log tokens used and cost per call to a file beside the requests. Run 10
  requests per model first and read them before the full run. Requests are short, so the whole job
  should be a small fraction of either budget; confirm that with the printed estimate, not this sentence.

## Rules that bite here

- Every tool message in a conversation is a pinned result, unchanged. Nothing in an answer comes
  from the register or from a generator.
- Generated requests are drafts until the owner has read a sample. Never present the set as reviewed.
- `data/datasets/` holds real names, including sole traders and DFAT-listed people. It goes to DVC,
  never `git add`. Do not send tool results or answers to an API: only the given attributes go out.
  The given attributes include real people's names and ABNs. Ask the owner before the first call
  whether person and sole-trader frames may be sent to Groq and Anthropic, or must keep template
  requests (or use invented stand-in values that are swapped back after generation).
- Never load a register snapshot table whole (`to_pylist`, `to_pandas`); it killed the host on
  2026-11-14. Use filters and column lists.
- The owner runs the experiments. Deliver commands, data and proofs; do not train or score models
  and report results as theirs.
- A choice between real alternatives gets a record in `docs/decisions.yaml` (next id: 51).
- Keep each change under about 500 lines and 10 code files. There is no `make test`; run
  `uv run pytest tests -q`, then `make scan`. On this machine `uv` is at `~/.local/bin/uv` and
  system `python3` is broken, so use `.venv/bin/python`.

## Questions to put to the owner early

1. Which compact answer format, after seeing the measured token counts?
2. May real people's names and sole-trader ABNs be sent to the generators?
3. Hold one generator model out of training for eval?
4. Show the model only the tools this task uses?
5. What is Orpheus for?
6. May the provider packages be added, at which pinned versions?

## Done means

- Every frame has a model-written, program-checked request with recorded provenance, or a counted fallback.
- Answers are in the format the owner chose, with measured token counts per target tokenizer, before and after.
- Verify-and-enrich frames with a contradicted attribute exist for each ABR field.
- The system prompt states the task in the dataset and the eval task alike.
- `split` and `audit` pass, tests pass, spend is logged and inside both budgets, and the owner has
  a sample to read.
