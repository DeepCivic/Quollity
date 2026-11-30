# Small-scale tests of the three models, on this machine

Written for the owner, 2026-11-16. Nothing here uses a GPU or costs money. The aim is to prove the whole chain
works for each model (score it, train it a little, score it again) and to see whether training moves the
numbers at all, before any GPU is rented.

**The three models:** Phi-4-mini, SmolLM3-3B and Llama-3.2-3B-Instruct.

## Before you start (once)

1. **The tool servers must be running-ready.** The score runs the real ABR and sanctions servers in podman
   containers. Follow `docs/tool-environments.md`: `quollity tools fetch`, the `abr_guid` secret, then
   `quollity tools register`. *I could not check this part: podman does not start from my sandbox, so I have not
   run a single scored case. The first thing to do is the one-case check below.*
2. **Use `.venv/bin/quollity` for every command**, not `make sync` or a bare `uv sync`: they remove the training
   and evaluation packages.
3. **Free memory.** Training needs about 10–13 GB of RAM. Close big programs, then run
   `ulimit -v 37748736` in the same terminal. That caps the run at 36 GB, so a runaway run stops itself and
   cannot take the machine down (one did on 2026-11-14).
4. **Don't run two things at once.** Training uses every core; scoring while it runs slows both and the
   times below no longer hold.

## The one-case check (about 5 minutes)

Run this first with Phi. It proves the servers, the model and the scoring work together, and it gives the one
number I couldn't measure: how long the tool servers take.

```sh
.venv/bin/quollity eval --dataset data/datasets/assemble-v1 --servers abr,sanctions \
  --model hf/runs/models/Phi-4-mini-instruct -M chat_template=@src/quollity/train/templates/phi-4-mini-tools.jinja \
  -M dtype=bfloat16 -M do_sample=false --allow-unadjudicated --limit 1
```

Note the wall time. If it fails, send me the last 20 lines.

## Per model: three steps

`--sample 34` picks 34 of the 159 cases, two from each of the 17 kinds of case, the same 34 every time. (`--limit`
takes the first N, and those are only two kinds, so don't use it for this.)

**The scores are provisional.** Nobody has reviewed the cases yet, so `--allow-unadjudicated` is needed and the
numbers are draft numbers.

### 1. Baseline: the untrained model on 34 cases

| Model | Command | Expected time |
| :--- | :--- | :--- |
| Phi-4-mini | `.venv/bin/quollity eval --dataset data/datasets/assemble-v1 --servers abr,sanctions --model hf/runs/models/Phi-4-mini-instruct -M chat_template=@src/quollity/train/templates/phi-4-mini-tools.jinja -M dtype=bfloat16 -M do_sample=false --allow-unadjudicated --sample 34` | about 50 min |
| SmolLM3-3B | `... --model hf/runs/models/SmolLM3-3B -M chat_template=@src/quollity/train/templates/smollm3-3b-tools.jinja ...` (the rest as above) | about 1 h 05 min |
| Llama-3.2-3B | `... --model hf/runs/models/Llama-3.2-3B-Instruct -M chat_template=@src/quollity/train/templates/llama-3.2-3b-tools.jinja ...` (the rest as above) | about 1 h 15 min |

The command prints a `run_id=...` line at the end. **Write it down.** It is the baseline.

*Expected time is an extrapolation, model time only:* I timed each model's forward pass on this CPU and applied
it to the real conversation lengths of 70 training rows (34 cases × about 84, 109 and 133 seconds). The tool
servers' time (the ABR is a live web call) comes on top and is not measured. A model that loops and calls tools
repeatedly can take up to about twice as long (a case stops after 20 messages).

### 2. Short training run: 150 steps

Each step trains on one conversation, so 150 steps is about a third of the 490. The same 150 for every
model, so the three see the same amount of data.

| Model | Command | Expected time |
| :--- | :--- | :--- |
| Phi-4-mini | `.venv/bin/quollity train --config src/quollity/train/configs/assemble-v1-phi-4-mini.yaml --max-steps 150` | about 4 h |
| SmolLM3-3B | `.venv/bin/quollity train --config src/quollity/train/configs/assemble-v1-smollm3-3b.yaml --max-steps 150` | about 8 h |
| Llama-3.2-3B | `.venv/bin/quollity train --config src/quollity/train/configs/assemble-v1-llama-3.2-3b.yaml --max-steps 150` | about 10 h |

*Extrapolated from short runs:* 2 steps each of Phi, SmolLM3 and Llama (96.7, 175 and 215 seconds a step), all
under the same 36 GB memory cap (re-measured for Phi on 2026-11-16; it matched the earlier uncapped 96 s). Phi's
rows are shorter (about 3.5k tokens against 5.5k and 6.5k), which is part of why it is faster. Each is a rough
figure (±25%), because rows differ in length. All three fit one night; start
Llama in the evening. Training prints `model_id=m-...` at the end: **write that down too**, it names the trained
adapter.

For reference, a full epoch on this machine would be about 15 h (Phi), 26 h (SmolLM3) and 32 h (Llama). That is
why the full runs go to rented GPUs.

### 3. Re-score: the trained model on the same 34 cases

Merge the adapter into a complete model (about a minute, and it writes a 15 GB folder under `runs/merged/`):

```sh
.venv/bin/quollity merge --model-id <model_id from step 2> --out runs/merged/<name>-s150
```

then run the baseline command again with two changes: the model becomes `hf/runs/merged/<name>-s150`, and add
`--mlflow-model-id <model_id from step 2>`. Everything else stays identical, including `--sample 34`.

**Name the folder with the model's name** (`phi-4-mini-s150`, `smollm3-3b-s150`, `llama-3.2-3b-s150`). The
harness picks how it reads tool calls from the path: a path with `llama` in it uses the Llama reader, and the
other two models must not have `llama` in theirs.

Compare the two runs:

```sh
.venv/bin/quollity compare <baseline run_id> <re-score run_id>
```

## How to read the result

Four rates, each from 0 to 1, for baseline and re-score:

| Number | Plain meaning |
| :--- | :--- |
| `tool_selection` | Did it call the right tools, and not the wrong ones? |
| `argument_construction` | Did it pass the right values (the ABN, the name) to them? |
| `task_completion` | Is the final answer the right one? |
| `abstention` | When it should say "I can't do this", does it? (Only about 4 of the 34 cases test this, so treat it as a rough signal.) |

**This is a smoke test, not a verdict.** With 34 cases, one case is about 3 points, so a change of under about
10 points is noise. A short run on a third of the data can show the model learning the format (more correct tool
calls) before it learns the task. What the test is for:

- **The chain works.** Every step ran for every model and left a run you can compare.
- **Training moves something.** If `tool_selection` and `argument_construction` rise for a model, training
  works for it. If nothing moves for any model, tell me before spending on a GPU.
- **Don't pick a winner from it.** The untrained models start from different places, and the cases are drafts.

**Next:** once you're satisfied, the full epochs run on a rented GPU (Vast.ai or RunPod, your choice), in a
later change.
