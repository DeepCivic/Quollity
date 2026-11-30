# Seed: Phi-4-mini test epoch

> **Status, end of 2026-11-15: superseded.** The work below was done in the thread that wrote this seed
> (decision 36). The epoch config is `src/quollity/train/configs/assemble-v1-phi-4-mini.yaml`. The 2-step
> proof is MLflow run `5d58a13990274ef2928da663a0e85671`. What is still open: the compact answer format, and
> the bar for ruling Phi out. Both wait for the owner's epoch and baseline results.

Written 2026-11-15 as the opening prompt for a new thread. This replaces the plan in
`docs/handoff-first-test-epoch.md` for the first model. That file still has the background. Nothing it
describes is committed: the whole working tree is uncommitted, including `docs/chat-templates/`.

## Goal

Give the owner one command that trains **Phi-4-mini-instruct** for one full epoch of
`data/datasets/assemble-v1/train.jsonl`, with the preflight returning `verified`. The owner runs it.

**Why Phi goes first.** It has the weakest-sourced format of the three, and it is the cheapest to train
(1.71M rendered tokens against 2.67M for SmolLM3 and 3.20M for Llama). If Phi can be ruled out, the owner
wants to know before any real training run. Deciding whether Phi is ruled out is the owner's call, not
this thread's. This thread delivers what the owner needs to decide: a scoreable model, a baseline
command and an epoch command.

## Read first

1. `AGENTS.md`
2. `docs/chat-templates/README.md`, then `docs/chat-templates/phi-4-mini.md`. These are the evidence for
   the Phi template: the probe, the full template and its known weaknesses.
3. The "Rules that bite here" section of `docs/handoff-first-test-epoch.md`, and its machine facts:
   `.venv/bin/python`, no CUDA, 61 GB RAM, the 2026-11-14 OOM.
4. `docs/training.md` and `docs/evaluation.md`.

## Known facts (measured 2026-11-15)

- **Template.** With the template in `docs/chat-templates/phi-4-mini.md`, all 490 rows pass and the
  preflight returns `verified`. Rendered tokens: min 2,494, median 3,364, max 5,978. On row 0, 290 of
  3,763 tokens are trained: two calls and the answer.
- **Remote code.** The model loads as the built-in `transformers...phi3.modeling_phi3.Phi3ForCausalLM`
  with `trust_remote_code=False`. Nothing under `src/` passes `trust_remote_code`.
- **Memory.** A capped load worked: `ulimit -v 25165824` (24 GB). The host had 43 GB available.
- **Format.** Phi's call format (`[{"name", "parameters"}]<|end|>`) was inferred from one greedy
  generation. Its result format (`<|tool|>…<|end|>`) is the stock template's rendering and is
  unconfirmed. The flattened tool list drops `required`, `title`, enums and nested types.
- **Before training, Phi got the arguments wrong in one sample.** It called `lookup_abn` with
  `"abn": "ABN 12340036043"` (an added `ABN ` prefix) and an invented `"source": "local"`. One sample is
  not a measurement.
- **Origin.** Each folder in `runs/models/` is a direct download from Hugging Face (owner, 2026-11-15).
  For Phi that is `microsoft/Phi-4-mini-instruct`.
- **Eval scoreability (former step 5, done 2026-11-15).** The details are in `docs/chat-templates/phi-4-mini.md`,
  "Measured 2026-11-15 (second pass)". The template there was fixed to accept Inspect's tool-call shape;
  the first version crashed on the eval's second turn. Inspect's fallback parser reads Phi's calls, except
  ones whose arguments hold objects (none of the 873 trained calls do). **One blocker remains, for every
  model:** `mcp_tooluse` uses `react()` with its default `submit()` tool. The training rows end in a prose
  answer and never call `submit`, so a trained model is told to "call submit" after each answer and loops
  to `message_limit`. The submit tool also makes the eval's tool list differ from training.
- **QLoRA on this host (done 2026-11-15).** `model.load_in_4bit: true` in a training config loads NF4
  weights through bitsandbytes and prepares them for LoRA (`sft.quantization_config`). It is tagged
  `quollity.train.method`. bitsandbytes is **not** a declared dependency yet; it was tested from a scratch
  `--target` install of 0.50.2 (released 2026-08-27). On Phi-4-mini, CPU, 512 tokens, one forward and
  backward pass: QLoRA took 7.8 s with a 4.07 GB model footprint; bf16 LoRA took 5.5–5.8 s with 7.67 GB.
  Peak RSS was 12.3 GB for both. bitsandbytes logged that the optional `kernels` package (a faster CPU
  4-bit kernel) is absent; not tested with it.
- **Tool-list and full-schema token counts** for Phi are in the same page.

## Work, in order

1. **Template into code.** Copy the template verbatim from `docs/chat-templates/phi-4-mini.md` to
   `src/quollity/train/templates/phi-4-mini-tools.jinja`. Add a test that loads the real tokenizer with this
   template and runs `tooltemplate.preflight` on `train.jsonl`. Skip it when `runs/models/` or the data is
   absent. Record **decision 36**: Phi first, and the template's three sources (README for the tool list,
   the probe for calls, stock for results), citing `docs/chat-templates/`. Leave the Llama and SmolLM3
   templates as docs; they are not this change.
2. **Pin the model's identity (old gap 3).** A local path currently records `quollity.hf.revision=main`,
   which pins nothing. The copy came from the Hub, so find the commit it matches: compare each local
   file's sha256 against the Hub's LFS `oid` for the files in that commit. Start at `main`, and walk back
   through the history if `main` doesn't match. Then record the matched commit SHA and a hash of the
   weights in the run record. If no commit matches, record the weight hash only and say so. Don't treat
   a match on a single file as a match.
3. **Lock in "no remote code" (old gap 4).** Add a test that would fail if the trainer loads Phi with
   remote code.
4. **Gradient checkpointing (old gap 5).** Add `training.gradient_checkpointing` as a config field and
   pass it to TRL. Set `max_length` above the measured maximum of 5,978.
5. **Eval ending.** Done except the `submit` mismatch above. Changing how the eval ends a task changes the
   eval for every model: ask the owner (see below), then record it as a decision and bump `TASK_VERSION`.
   Don't write a Phi parser; the fallback reads every trained call.
6. **Config.** Create `src/quollity/train/configs/assemble-v1-phi-4-mini.yaml` with:
   - `model.id: runs/models/Phi-4-mini-instruct`
   - `model.chat_template` set to the template from step 1
   - `dataset.path` set to the DVC-tracked `train.jsonl`
   - `allow_untracked: false`
   - `assistant_only_loss: true`
   - no `max_steps`
7. **2-step proof (old gap 6).** Run the trainer with `max_steps: 2` passed as a command-line override,
   not as a change to the config file. Check free memory first, and run under `ulimit -v`. Choose the
   cap from measured free memory and say what you chose. Report seconds per step, peak RSS and the
   implied epoch time, labelled as extrapolated. Also confirm that TRL's `assistant_only_loss` masked the
   way the tokenizer proof did. Don't present the loss as a result.
8. **Hand over** the epoch command. Once the eval-ending question is settled and built, also hand over a
   baseline eval command on the untrained model, so the epoch has something to be compared against. Both
   are for the owner to run.

## Still the owner's to decide (ask, don't assume)

The method is already decided: 4-bit QLoRA (owner, 2026-11-14). Don't offer plain LoRA as an alternative.

- **Approve bitsandbytes==0.50.2** in the `train` extra (ask-first). Until then the epoch can't use
  `load_in_4bit`.
- **How the eval ends a task.** Either drop the `submit` tool (`react(submit=False)`: the task ends when
  the model stops calling tools, which matches the training rows), or add a `submit` call to every
  training row. The first changes the eval only; the second changes the data for all three models.
- **Which compact answer format.** Measured counts are in `tools/answer_tokens.py`. Until it is chosen,
  the epoch trains on prose answers that will be replaced.
- **Tool list shown to the model.** It is measured now: 13 tools against the task's 4 is 1.71M against
  1.10M epoch tokens for Phi. It also changes what the model sees in use.
- **Flattened or full schema for Phi.** Full schema costs 49% more tokens with all 13 tools. With the
  task's 4 tools it costs 1.41M, less than today's flattened 13. Whether it helps Phi is not measured.
- **What result rules Phi out.** For example, no clear gain in tool selection and argument accuracy over
  the untrained baseline. The owner sets the margin.

## Done means

- Phi's template is in the repo, tested, and recorded as decision 36.
- The run record pins the Hub commit, or the weight hash, with what matched and what didn't.
- There is a 2-step proof with measured time per step, peak memory, the extrapolated epoch time, and
  masking confirmed inside TRL.
- The owner has the epoch command, plus a baseline eval command or a stated reason why Phi can't be
  scored yet.
- `uv run pytest tests -q` and `make scan` have been run, with their output reported.
