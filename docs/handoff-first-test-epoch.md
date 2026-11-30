# Seed: close the gaps to the first test epoch

Written 2026-11-15 as the opening prompt for a new thread. Nothing it describes is committed.

## Goal

Get `uv run quollity train --config <cfg>` able to run **one full epoch** of
`data/datasets/assemble-v1/train.jsonl` on at least one of the three target models, with the
tool-template preflight returning `verified`. The owner runs the epoch. This thread delivers the
config, chat templates, fixes and proofs, plus a measured 2-step run so the owner knows the
time and memory cost before starting.

## Read first

`AGENTS.md`, then `docs/training.md`, section 4 of `docs/handoff-assemble-requests.md`, and decisions 31
and 33–35 in `docs/decisions.yaml`. On this machine: `uv` is `~/.local/bin/uv`, system `python3` is
broken (use `.venv/bin/python`), there's no CUDA (torch 2.15.0+cpu), and you have a Ryzen 7 7800X3D with 61 GB RAM and 15 GB swap.

## What exists

- **Data:** `assemble-v1` is DVC-tracked (`data/datasets/assemble-v1.dvc`, pushed to `../.dvcstore`):
  490 training conversations, 159 eval cases. The requests are model-written drafts and no person has
  reviewed them. The answers are still the prose format that the compact format will replace. That
  doesn't block a test epoch.
- **Trainer:** `src/quollity/train/sft.py` uses TRL 1.17.1, PEFT 0.21.2 and transformers 5.22.1. It
  trains a LoRA adapter on CPU in fp32 or bf16 and records the run in MLflow. Leave `max_steps` out
  of the config to train by `num_train_epochs`. There's no 4-bit QLoRA path: bitsandbytes isn't
  installed, and adding it is an ask-first item.
- **Preflight:** `src/quollity/train/tooltemplate.py` renders every example before the model loads. On
  2026-11-15 it gained a check that renders each conversation with and without its calls. Before
  that, SmolLM3 passed 474 of 490 examples while dropping every call.
- **Models:** full local copies in `runs/models/` (gitignored). These are the paths to use as `model.id`:

| Model | Size | Arch, dtype, max positions | Preflight on train.jsonl (measured 2026-11-15) | Rendered tokens: min / median / max, epoch total |
| :--- | ---: | :--- | :--- | :--- |
| `runs/models/SmolLM3-3B` | 5.8 GB | SmolLM3ForCausalLM, bf16, 65,536 | 476/490 refused: the template drops `tool_calls` (each call becomes an empty assistant turn). The 14 that pass have no calls | 4,444 / 5,271 / 7,878, 2.64M |
| `runs/models/Phi-4-mini-instruct` | 7.2 GB | Phi3ForCausalLM, bf16, 131,072; ships `modeling_phi3.py` (`auto_map`) | 490/490 refused: the template ignores `tools=`. It reads tools only as a string on the system message. Moving them there by hand keeps the list, but each call still renders as an empty `<\|assistant\|><\|end\|>` | 187 / 1,000 / 3,581 (tools not rendered, so not comparable) |
| `runs/models/Llama-3.2-3B-Instruct` | 6.0 GB | LlamaForCausalLM, bf16, 131,072 | 450/490 refused, **on tool results only** (`screen_subject` 402, `lookup_abn` 261, `search_names` 129, `lookup_acn` 55). It does not report dropped calls | 5,533 / 6,508 / 9,449, 3.25M |

The measuring script is `preflight_targets.py` in the previous thread's scratchpad. Rewrite it if you
need it: load each tokenizer, run `tooltemplate.problems` on each row, count tokens with
`apply_chat_template`.

## Gaps to debug, in order

1. **Llama's result failures: real loss or false alarm?** The check looks for the first 60 characters
   of each tool result. Llama's template probably runs `tojson` on the `ipython` content: a Jinja
   string is iterable, so the result gets re-quoted and escaped. Render one failing example and read
   it before deciding anything. If the result is only escaped, decide whether training on a
   double-encoded result is acceptable, or pass results so the template leaves them alone. Don't
   loosen the preflight to get green. Llama is the likeliest first model because its template does
   keep the calls.
2. **Custom chat templates for SmolLM3 and Phi-4-mini** (`model.chat_template`). Each should follow
   the model's own documented tool-call format. Read it from the model's `README.md` and its
   template in `runs/models/`, not from memory, so that inference later sees the same format. Add
   `{% generation %}` markers so `assistant_only_loss: true` can mask everything but the calls and
   the answer. Prove the masking on one real example: print the labelled text, as the Qwen2.5 proof
   in `docs/training.md` does. Phi also needs its tools on the system message. That's a data
   adapter or template change, and it's yours to design.
3. **Model provenance for local paths.** `model.revision` defaults to `main`, and MLflow then records
   `quollity.hf.revision=main` for a local folder, which pins nothing. Find where these copies came from
   (no commit SHA is on disk; ask the owner) and record a real identity: the upstream SHA, or a
   hash of the weight files.
4. **Never load remote code.** Phi ships `modeling_phi3.py`. Transformers has `Phi3ForCausalLM`
   built in, so never pass `trust_remote_code=True`. Check that the trainer doesn't pick it up.
5. **Sequence length and memory.** Set `training.max_length` above the longest rendered example for
   the model you choose (9,449 tokens for Llama with the current tool list). The 13-tool list is
   about 4.4k of SmolLM3's 5.3k median. Showing only the tools the task uses is the owner's
   decision (handoff question 4); put the measured saving in front of them. Expect to need
   `gradient_checkpointing`. The trainer doesn't expose it yet, so add it as a config field.
6. **A measured 2-step run** (`max_steps: 2`) on the chosen model: seconds per step, peak RSS
   (the run records `resource.*`), and the epoch time that implies (steps × seconds, labelled as
   extrapolated). **This loads a 3B model at 5–9k tokens per step. On 2026-11-14 a large in-memory
   load got this host OOM-killed.** Check free memory first and run under a hard memory cap. If you
   can't set a cap from the sandbox, hand the owner the command instead of running it.
7. **Config.** Create `src/quollity/train/configs/assemble-v1-<model>.yaml` with `dataset.path` set to
   the DVC-tracked `train.jsonl`, `allow_untracked: false`, `assistant_only_loss: true`, and no
   `max_steps`, so the run trains one epoch.

## Owner decisions this may need (ask, don't assume)

- Which model goes first. Llama is suggested if gap 1 turns out to be a false alarm.
- Showing only the task's tools (gap 5).
- Whether to add bitsandbytes for 4-bit QLoRA, the round's stated method, at an exact pinned
  version. A plain-LoRA test epoch doesn't need it. Say which method the epoch uses.
- The answer format is still open. It doesn't block a test epoch, but the epoch then trains on
  answers that will be replaced. Say so.

## Rules that bite here

- The owner runs the experiments. Run only the 2-step proof, under the memory limit above, and
  never present a loss as a result.
- Report only measured numbers. Label arithmetic as arithmetic.
- No `git add` on `data/datasets/` or `runs/`. Commit only when the owner asks.
- Run `uv run pytest tests -q` and then `make scan` after each change. The slow tests need
  `QUOLLITY_RUN_SLOW=1`.
- A choice between real alternatives gets an entry in `docs/decisions.yaml`. The next id is 36.
- Keep each change under about 500 lines and 10 code files. Adding a dependency is ask-first.

## Done means

- One model's config passes the preflight as `verified` on all 490 rows, with `assistant_only_loss`
  masking proven on a real example.
- The model's identity is pinned in the run record.
- The 2-step run has a measured time per step and peak memory, plus the extrapolated epoch time.
- The owner has a single command for the epoch.
- The status of the other two models is stated per gap.
