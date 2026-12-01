# Training and scoring on a rented GPU (Vast.ai or RunPod)

Written for the owner, 2026-11-17. This takes you from an empty rented box to a baseline score, a trained model and
a re-score for each of the three models, then brings the record home. Decisions 64 (how data and the record travel)
and 65 (the CUDA build) are the reasons behind the steps. This is the by-hand route; a cloud job
([jobs.md](jobs.md), decision 61) does the renting and setup for you, but needs a cloud DVC remote and an MLflow server.

**What has been checked and what hasn't.** The bundle-and-`dvc pull` route, and that every command below exists with
the flags it is given. Nothing that needs a GPU or a rented box. The last section lists what that leaves.

## 1. Rent the box

| Need | Why |
| :--- | :--- |
| An NVIDIA driver that supports **CUDA 13.2 or newer** | torch 2.15.0 is only published for CUDA 13.2. The wheel brings its own CUDA runtime, so the image's CUDA toolkit doesn't matter; the host driver does. Filter on the CUDA version when you pick an offer. |
| **podman must run inside the box** | The scorer runs the ABR and sanctions servers in podman containers. Most rented boxes are themselves containers, where podman often can't start. On Vast.ai that points to a *VM* instance rather than a Docker one. **Not verified** on either provider: check it first (step 3). |
| A GPU with **24 GB** or more | Estimate, not measured: 4-bit QLoRA of a 3–4B model with rows up to 6k tokens. |
| **150 GB** disk | Three base models (about 8 GB each), merged models (`quollity merge` wrote about 15 GB per model locally), images and logs. |
| SSH with your key | Every step below goes over SSH. |

Put the box in your `~/.ssh/config` so the commands can call it `box`:

```
Host box
    HostName <ip from the provider>
    Port <ssh port from the provider>
    User root
```

## 2. Ship the repository, the data and the sanctions snapshots (on your machine)

Pick a folder that you can also create on your own machine without `sudo`. MLflow writes absolute paths into its
record, and step 8 brings the record home to the same path so the paths still work. Use a new name for each box:

```sh
BOXDIR="$HOME/quollity-remote/box1"                    # expanded here, so the box gets the same path as yours
git bundle create /tmp/quollity.bundle "$(git branch --show-current)"
ssh box "mkdir -p '$BOXDIR'"
rsync -a /tmp/quollity.bundle box:"$BOXDIR/"
ssh box "git clone -q -b '$(git branch --show-current)' '$BOXDIR/quollity.bundle' '$BOXDIR/Quollity'"
rsync -a .dvcstore/ box:"$BOXDIR/Quollity/.dvcstore/"                            # 12 MB: the DVC remote, as is
rsync -a tools/mcp/vendor/sanctions-data/ box:"$BOXDIR/Quollity/tools/mcp/vendor/sanctions-data/"   # 8 MB
rsync -a web/dist/ box:"$BOXDIR/Quollity/web/dist/"                              # the built surface UI
```

The bundle carries your commit, so the box records the same `quollity.env.code.commit` as your machine. Nothing here
needs a password or a key: `.dvc/config` points at `../.dvcstore`, and the copy puts the store exactly there.
**Commit first:** the bundle carries only commits, not uncommitted edits.

## 3. Set the box up (on the box: `ssh box`, then `tmux`)

Work inside `tmux`, so that losing the connection doesn't kill a run. Reattach later with `tmux attach`.

```sh
export BOXDIR=<the path from step 2, written out in full>   # it is not set on the box until you do this
cd "$BOXDIR/Quollity"
curl -LsSf https://astral.sh/uv/install.sh | sh && . "$HOME/.local/bin/env"
uv sync --frozen --extra train --extra eval         # never `make sync` or bare `uv sync`: they remove train and eval
# uv.lock holds the CPU build of torch (decision 8); swap in the CUDA 13.2 build of the same version,
# as a cloud job with --gpus does (src/quollity/jobs/cloud.py). A later `uv sync` swaps it back.
uv pip install --reinstall-package torch torch==2.15.0 --index-url https://download.pytorch.org/whl/cu132
.venv/bin/python -c "import torch; print(torch.__version__, torch.cuda.is_available(), torch.cuda.get_device_name(0))"
```

You want `2.15.0+cu132 True <the GPU's name>`. If it says `False`, the driver is too old for CUDA 13.2: stop and
rent another box.

**Data:**

```sh
.venv/bin/dvc pull data/datasets/assemble-v1.dvc && .venv/bin/dvc status   # "Data and pipelines are up to date."
```

**Base models.** These are downloads at the commits the configs pin. Training checks the weights' sha256 against
those pins and refuses a copy that differs. Llama is gated, so it needs your Hugging Face token. Type it in, so
that it lives only in this shell and never in a file:

```sh
read -rs HF_TOKEN && export HF_TOKEN
.venv/bin/hf download microsoft/Phi-4-mini-instruct --revision cfbefacb99257ffa30c83adab238a50856ac3083 --local-dir runs/models/Phi-4-mini-instruct
.venv/bin/hf download HuggingFaceTB/SmolLM3-3B --revision a07cc9a04f16550a088caea529712d1d335b0ac1 --local-dir runs/models/SmolLM3-3B
.venv/bin/hf download meta-llama/Llama-3.2-3B-Instruct --revision 0cb88a4f764b7a12671c53f0838cd831a0843b95 --local-dir runs/models/Llama-3.2-3B-Instruct
```

**Tool servers.** First check that podman works. If `podman info` fails, this box can't score; see the table in
step 1.

```sh
podman info >/dev/null && echo podman-ok
read -rs ABR_GUID && printf %s "$ABR_GUID" | podman secret create abr_guid - && unset ABR_GUID
.venv/bin/quollity tools fetch abr sanctions       # clones civic-lab at the pins, builds both images
.venv/bin/quollity tools register abr sanctions    # the box's record starts empty, so register here too
```

On this machine, `register sanctions` printed
`sanctions: registered io.github.DeepCivic/sanctions-au 0.2.0-screening digest b2ddaa3abb40f6fd`, and abr's digest
is `45608dbbab2d5e16`. The box should print the same digests. A different digest means the server isn't the one
the cases were written against: stop and tell me.

## 4. The one-case check (Phi, a few minutes)

```sh
.venv/bin/quollity eval --dataset data/datasets/assemble-v1 --servers abr,sanctions \
  --model hf/runs/models/Phi-4-mini-instruct -M chat_template=@src/quollity/train/templates/phi-4-mini-tools.jinja \
  -M dtype=bfloat16 -M do_sample=false -M device=cuda:0 --allow-unadjudicated --limit 1
```

It ends with a `run_id=...` line. If it fails, send me the last 20 lines.

## 5. Baseline: each untrained model on all 159 cases

These are the same flags as the local runbook (`docs/runbook-small-scale-tests.md`), plus `-M device=cuda:0`, and
without `--sample` so that every case is scored. To compare with a local 34-case run instead, add `--sample 34`.
**Write down each `run_id`.**

```sh
.venv/bin/quollity eval --dataset data/datasets/assemble-v1 --servers abr,sanctions --model hf/runs/models/Phi-4-mini-instruct -M chat_template=@src/quollity/train/templates/phi-4-mini-tools.jinja -M dtype=bfloat16 -M do_sample=false -M device=cuda:0 --allow-unadjudicated
.venv/bin/quollity eval --dataset data/datasets/assemble-v1 --servers abr,sanctions --model hf/runs/models/SmolLM3-3B -M chat_template=@src/quollity/train/templates/smollm3-3b-tools.jinja -M dtype=bfloat16 -M do_sample=false -M device=cuda:0 --allow-unadjudicated
.venv/bin/quollity eval --dataset data/datasets/assemble-v1 --servers abr,sanctions --model hf/runs/models/Llama-3.2-3B-Instruct -M chat_template=@src/quollity/train/templates/llama-3.2-3b-tools.jinja -M dtype=bfloat16 -M do_sample=false -M device=cuda:0 --allow-unadjudicated
```

The scores are provisional for the same reason as locally: nobody has reviewed the cases yet.

## 6. Train: one full epoch each

The configs say `device: cpu`. `--device cuda` overrides that for this run only. The file stays as it is, and the
run is tagged `quollity.train.device_override=cuda`. Leave out `--max-steps`: that gives the full epoch the configs
describe (490 rows). **Write down each `model_id=m-...`.**

```sh
.venv/bin/quollity train --config src/quollity/train/configs/assemble-v1-phi-4-mini.yaml --device cuda
.venv/bin/quollity train --config src/quollity/train/configs/assemble-v1-smollm3-3b.yaml --device cuda
.venv/bin/quollity train --config src/quollity/train/configs/assemble-v1-llama-3.2-3b.yaml --device cuda
```

The three runs called `*-epoch1` already in your local MLflow are **2-step proof runs** (`max_steps=2`), not
epochs. Don't score them as trained models.

## 7. Re-score: merge, score the trained model, compare

For each model: merge, score with the baseline command, changing only `--model` and adding `--mlflow-model-id`,
then compare against that model's baseline. Keep the model's name in the folder name. The scorer picks how to read
tool calls from the path: a path containing `llama` gets the Llama reader, and the other two must not contain
`llama`.

```sh
.venv/bin/quollity merge --model-id <Phi model_id> --out runs/merged/phi-4-mini-e1
.venv/bin/quollity eval --dataset data/datasets/assemble-v1 --servers abr,sanctions --model hf/runs/merged/phi-4-mini-e1 -M chat_template=@src/quollity/train/templates/phi-4-mini-tools.jinja -M dtype=bfloat16 -M do_sample=false -M device=cuda:0 --allow-unadjudicated --mlflow-model-id <Phi model_id>
.venv/bin/quollity compare <Phi baseline run_id> <Phi re-score run_id>

.venv/bin/quollity merge --model-id <SmolLM3 model_id> --out runs/merged/smollm3-3b-e1
.venv/bin/quollity eval --dataset data/datasets/assemble-v1 --servers abr,sanctions --model hf/runs/merged/smollm3-3b-e1 -M chat_template=@src/quollity/train/templates/smollm3-3b-tools.jinja -M dtype=bfloat16 -M do_sample=false -M device=cuda:0 --allow-unadjudicated --mlflow-model-id <SmolLM3 model_id>
.venv/bin/quollity compare <SmolLM3 baseline run_id> <SmolLM3 re-score run_id>

.venv/bin/quollity merge --model-id <Llama model_id> --out runs/merged/llama-3.2-3b-e1
.venv/bin/quollity eval --dataset data/datasets/assemble-v1 --servers abr,sanctions --model hf/runs/merged/llama-3.2-3b-e1 -M chat_template=@src/quollity/train/templates/llama-3.2-3b-tools.jinja -M dtype=bfloat16 -M do_sample=false -M device=cuda:0 --allow-unadjudicated --mlflow-model-id <Llama model_id>
.venv/bin/quollity compare <Llama baseline run_id> <Llama re-score run_id>
```

The four numbers mean what they mean in the runbook ("How to read the result"). With 159 cases, one case is
about 0.6 points rather than 3.

## 8. Watch it, then bring the record home

**Watch, through a tunnel.** `quollity surface` has no login. Keep it on the box's loopback address (its default,
`127.0.0.1:8600`) and reach it through SSH. **Never use `--allow-remote` on a rented box:** it would put an
unauthenticated page on the public internet.

```sh
# on the box, in its own tmux window
.venv/bin/quollity surface
# on your machine
ssh -N -L 8600:127.0.0.1:8600 box        # then open http://127.0.0.1:8600
```

**Bring the record home before you destroy the box.** The box keeps its own MLflow record (`mlflow.db`, with the
adapters under `mlruns/`). It isn't merged into yours: copy it to the same path on your machine, so that the
absolute artifact paths inside it still work.

```sh
# on your machine, with the same BOXDIR as step 2
mkdir -p "$BOXDIR/Quollity/runs"
rsync -a box:"$BOXDIR/Quollity/mlflow.db" box:"$BOXDIR/Quollity/mlruns" "$BOXDIR/Quollity/"
rsync -a box:"$BOXDIR/Quollity/runs/inspect-logs" "$BOXDIR/Quollity/runs/"
# read it from your own repository
MLFLOW_TRACKING_URI="sqlite:///$BOXDIR/Quollity/mlflow.db" .venv/bin/quollity surface
```

The merged models (about 15 GB each) stay behind. `quollity merge` rebuilds one from its `model_id` and the record.

## What I could not verify

- **Anything on a GPU.** Whether CUDA 13.2 torch loads on a given host, how fast training and scoring are, whether
  24 GB is enough, and whether `bf16` and bitsandbytes' 4-bit kernels behave there. No GPU is visible here.
- **podman inside a rented box**, on either provider. Without it, step 3 stops and nothing can be scored.
- **Provider details:** the names of their CUDA filters, whether `tmux` is in the image, and the SSH user (`root`
  is common, not universal).
- **Reopening a box record at home** (step 8). It follows from how MLflow stores artifact paths, but I have not
  done the round trip.
- **The Hugging Face downloads at the pinned commits.** The commits and sha256 pins come from the configs. Training
  checks the weights; scoring doesn't.

Checked on the owner's machine on 2026-11-17, before the rename to Quollity: the bundle clone plus `dvc pull` from
a copied `.dvcstore`, run in a scratch folder with `.dvc/config` unchanged (`14 files added`, then `Data and
pipelines are up to date.`), and the eval start-up check (`environments`) for abr and sanctions.

Checked on 2026-12-01, after the rename: every `quollity` subcommand above exists, with every flag it is given
here (`--help` of each). The torch swap in step 3 is the command a cloud GPU job runs; it has not been run on a
GPU box. This guide first installed torch through a `gpu` extra, which was never merged; the swap replaced it.
