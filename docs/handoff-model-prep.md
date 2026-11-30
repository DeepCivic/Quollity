# Seed: bring SmolLM3 and Llama to Phi's state, then small-scale tests on this host

Written 2026-11-16 as the opening prompt for a new thread. Nothing from the 2026-11-15 sessions is
committed: the whole working tree is uncommitted, including everything this seed points at.

## Goal

The owner wants a **baseline** for all three target models, and small-scale tests on this CPU host,
**before** paying for any GPU time. The full epochs will run later on rented GPUs (Vast.ai or RunPod, the
owner's choice). A baseline is the untrained model scored on the 159 eval cases in
`data/datasets/assemble-v1/`; each trained model is compared against it.

Phi-4-mini is ready (decision 36). Your job is to bring **SmolLM3-3B** and **Llama-3.2-3B-Instruct** to the
same state. Then hand the owner a small-scale test plan they can run here. For each model it covers a
baseline on a sample of cases, a short training run, and the same sample re-scored on the trained adapter.
The plan proves the whole chain works end to end and shows whether training moves the numbers, before
any money is spent.

**The owner is a business user.** They run the experiments; you build the platform
(`owner-wants-platform-not-experiments`). Make the engineering calls yourself and record them. Bring the
owner only real business choices, in plain words, with measured numbers. Unfinished work or an unmeasured
input is not a decision, and neither is a choice the owner already made. On 2026-11-15 the owner pushed back
twice: once on "decisions" that were undelivered work, and once on being given blockers on the way to the
test epoch.

## Read first

1. `AGENTS.md`.
2. Decision 36 in `docs/decisions.yaml`. It is what was done for Phi and is the pattern to copy.
3. `docs/chat-templates/README.md`, `smollm3-3b.md`, `llama-3.2-3b.md`. These hold each template as a diff
   against stock, and the evidence for it.
4. `docs/chat-templates/phi-4-mini.md`, section "Measured 2026-11-15 (second pass)". It covers how Inspect's
   `hf/` provider renders and parses tool calls; both new templates need the same check.
5. Worked examples: `src/quollity/train/configs/assemble-v1-phi-4-mini.yaml`, `tests/test_train_phi.py`,
   `src/quollity/train/sft.py` (`weights_identity`, `quantization_config`, `--max-steps`).

## Already decided (don't reopen)

- Method: 4-bit QLoRA (`model.load_in_4bit: true`). bitsandbytes==0.50.2 is in the `train` extra.
- Tools: all 13 tools of the abr and sanctions-au servers, as the training data already has them.
- The answers stay prose for these epochs. The compact format comes later and is not a blocker.
- The eval ends a sample when the model answers without a tool call (`react(submit=False)`, TASK_VERSION 2).
- Weights are pinned: `model.hub: {id, commit}` plus `model.weights_sha256`, matched with `tools/hub_match.py`.
- **No GPU work yet** (owner, 2026-11-16). Don't change the torch index or add CUDA extras. The rented GPU
  runs come after the small-scale tests, in a later change.

## Known facts

| | SmolLM3-3B | Llama-3.2-3B-Instruct |
| :--- | :--- | :--- |
| Hub repo | `HuggingFaceTB/SmolLM3-3B` | `meta-llama/Llama-3.2-3B-Instruct` (gated) |
| Local copy | All 12 files match commit `a07cc9a04f16550a088caea529712d1d335b0ac1` | All 12 files match commit `0cb88a4f764b7a12671c53f0838cd831a0843b95` (verified 2026-11-16 with the owner's token; the Hub's `original/` pickle files were not downloaded and aren't needed) |
| Weight sha256 | `model-00001-of-00002.safetensors`: `e5eed4113a925264c33e3cdf76cd9f547c06a207ef2270914a7274a2bf685ffd`; `model-00002-of-00002.safetensors`: `6c3ad90646457295723e4da5ee8afac47006e20407b122df5174693dd8d68a43` | `model-00001-of-00002.safetensors`: `13cbd6d16e927a0c5bad54102514e6e18b4a47b3a6eb911e39d678d328d19f55`; `model-00002-of-00002.safetensors`: `7b770216613ac5c34d7c54bdff1fa616bc4e338a9d0b20af6303e48c295ee23c` |
| Template | Stock + 2 edits (stock already has `{% generation %}` markers) | Stock + 1 edit + `{% generation %}` markers |
| Rendered tokens min / median / max | 4,450 / 5,344 / 7,995 | 5,533 / 6,415 / 9,060 |
| Epoch tokens | 2,674,521 | 3,199,953 |
| Known template issue | Stamps today's date into the system turn, so renders change day to day | Same, plus tool results JSON-encoded twice (nothing lost) |

For Phi on this host (2026-11-15, QLoRA with gradient checkpointing): about 96 s per step, 12.8 GB peak RSS,
an epoch extrapolated at about 15 h. Without checkpointing it used 32 GB on rows averaging about 3k tokens.
**Don't turn checkpointing off on this host**: the longest rows would likely pass 61 GB, and on 2026-11-14 a
run killed the host.

## Work, in order

1. **Templates into code.** Apply each diff from its page and save the results as
   `src/quollity/train/templates/smollm3-3b-tools.jinja` and `llama-3.2-3b-tools.jinja`. Re-run the preflight on all
   490 rows; it must return `verified`. Make the rendered date fixed, not the clock's, so the same row renders
   the same way every day. Check the tokens per row against the table above and say why if they moved.
2. **Eval compatibility.** For each template, repeat the Phi check: render a two-turn conversation in
   Inspect's shape (`tool_calls: [{id, function: "<name>", arguments: {...}}]`; tools as
   `{name, description, parameters}`) and in the training shape. It must render identically, not crash. Phi's
   first template crashed exactly here. Then feed the call format the model is trained to emit into
   `HFHandler(<model name>).parse_assistant_response`. The model name decides the parser: a path containing
   `llama` uses the llama parser, and anything else falls back to `parse_unknown_tool_calls`. If a model's calls
   don't parse, report it with the evidence and record the fix you choose as a decision. Don't stop to ask.
3. **Configs, tests, pinning.** Write `assemble-v1-smollm3-3b.yaml` and `assemble-v1-llama-3.2-3b.yaml` on the
   Phi config's pattern. Check LoRA `target_modules` against each architecture's layer names, and set
   `max_length` above the measured maximum. Both models get `hub` and `weights_sha256` from the table; both are
   verified, so there is no need to re-hash. Extend
   `tests/test_train_phi.py` (or parametrise it) so each model's template, eval shape and no-remote-code load
   are tested and skipped when the model is absent.
4. **Merge path.** Check that `quollity merge` works on a QLoRA adapter: run it on the Phi 2-step adapter from
   run `5d58a13990274ef2928da663a0e85671`, and check that the merged folder loads through Inspect's `hf/`
   provider (`-M model_path=`) with the Phi template. Fix it if not. Don't run `make sync`: plain `uv sync`
   removes the train and eval extras. Use `uv sync --extra train --extra eval`.
5. **Proof on this host.** A 2-step run per new model, through `quollity train --max-steps 2`, under `ulimit -v`
   set from measured free memory (state what you chose). Report seconds per step, peak RSS and the
   extrapolated CPU epoch time, labelled as extrapolated. Confirm that TRL's masks equal the tokenizer's on 3
   rows, as was done for Phi (decision 36). Don't present the loss as a result.
6. **Hand over** a short runbook, `docs/runbook-small-scale-tests.md`, written for the owner. For each of the
   three models it gives:
   - **Baseline on a sample:** `quollity eval --dataset data/datasets/assemble-v1 --servers abr,sanctions
     --model hf/runs/models/<model> -M chat_template=@<template> -M dtype=bfloat16 -M do_sample=false
     --allow-unadjudicated --limit <N>`. Pick N so the sample covers the case kinds; if `--limit` takes the
     first N cases, check that they aren't all one kind, and fix the sampling if they are. State the
     expected run time. If the servers are running, time one case (`--limit 1`); otherwise say it is not
     measured. Say that the cases are not yet reviewed by a person, so the scores are provisional.
   - **Short training run:** `quollity train --config <config> --max-steps <S>`. Choose S so each model's run
     fits about one night on this host, using the step 5 times, and give the extrapolated hours.
   - **Re-score:** merge the adapter, then the same eval with the same N cases on the merged model.
   - **How to read the result:** which numbers to compare (tool selection, argument construction, task
     completion, abstention), and that a short run on a small sample is a smoke test, not a verdict on
     the model.
   End with one line on what comes next: full epochs on a rented GPU once the owner is satisfied.

## Rules that bite here

- `HF_TOKEN` is in `.env` (gitignored). The file isn't shell-sourceable: `set -a; . ./.env` loads nothing.
  Parse the one line in Python and pass it in a child process's environment. Never print, log or commit
  the token, and never pass it to a command whose output you show.

- Use `.venv/bin/python` and `~/.local/bin/uv`; system `python3` is broken. There is no `make test`: run
  `uv run pytest tests -q`, then `make scan`, and report what they printed.
- Never `to_pylist` a register snapshot table. The data here is `train.jsonl` and `cases.jsonl`, both small.
- Keep each change under about 500 lines and 10 code files. Steps 1–3 and steps 4–6 can be separate changes.
- Don't commit unless the owner asks. The tree already holds two sessions of uncommitted work.

## Done means

- SmolLM3 and Llama have tested templates in code, configs, and pinned identities (or a stated reason why not).
- Each template renders Inspect's tool-call shape identically to training, and each model's calls parse back.
- A 2-step proof per new model on this host, with numbers.
- `quollity merge` is shown to work on a QLoRA adapter, and the merged model loads in the eval.
- The owner has a runbook for small-scale tests on all three models, in plain words, with expected run times.
- No GPU or packaging change.
