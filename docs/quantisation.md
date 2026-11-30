# Quantisation

`quollity quantise` turns a Hugging Face model directory into a quantised GGUF with the
pinned llama.cpp build and records it as a LoggedModel with lineage (decision 13).
`quollity serve` runs that GGUF behind an OpenAI-compatible endpoint so the same evaluation
and the performance benchmark can be pointed at it.

```sh
uv run quollity quantise --fetch-only                      # once: binaries, source, converter env
uv run quollity quantise --model-path runs/merged/<name> --method Q8_0 --out runs/quant/<name>-q8
uv run quollity quantise --model-path runs/merged/<name> --method Q4_K_M --out runs/quant/<name>-q4
uv run quollity serve --model-id <quantised model id> --alias <name>-q8     # foreground
# in another shell, with the two `export` lines `serve` printed:
uv run quollity eval --model openai-api/llamacpp/<name>-q8 --mlflow-model-id <quantised model id> \
    --dataset data/evalsets/<set> --servers gleif,ausecon
uv run quollity compare <fp run id> <quantised run id> --attach
```

The parent defaults to the adapter id in `quollity-merge.json` when `--model-path` is a
`quollity merge` output; pass `--parent <LoggedModel id>` for a base model directory.

## What is recorded

| Where | What |
| :--- | :--- |
| LoggedModel, `quollity.lineage.kind=quantised`, `quollity.lineage.parent=<id>` | The GGUF (unless `--no-upload`), `quollity.quant.method`, `quollity.quant.build` (llama.cpp tag and commit), `quollity.gguf.sha256`, `quollity.gguf.bytes`, `quollity.gguf.path`, and the HF id and dataset hash copied from the parent |
| Run in experiment `quantise` | Params (method, intermediate precision, llama.cpp pin), `resource.*` metrics and energy tags, `gguf.bytes`, execution conditions, tags `quollity.model_id` and `quollity.parent_model_id` |
| `<out>/quollity-quantise.json` | The same ids, for scripting |

An evaluation run of the served model carries `quollity.model_id` and the contract's
`model.lineage_kind = quantised`, so `quollity compare` between the full-precision run and
the quantised run is the "quality versus compression" evidence the review asks for, and
`quollity perf` (docs/performance.md) against the same server gives the cost side.

## The pin

`tools/llama.cpp/spec.yaml` names one release build: the Linux x64 CPU archive by sha256
and the source commit that build was made from. `fetch` verifies the checksum before
extracting. It keeps the archive's library version links (`libllama.so.0` and the like),
which the binaries load by, and refuses any member or link that would escape the
directory. The converter
(`convert_hf_to_gguf.py`) pins its own transformers 4.57 and torch 2.11, older than this
repo's, so it runs from `tools/llama.cpp/env`, an interpreter built from its requirements
file with the in-tree `gguf-py`. The interpreter runs with `-E -s`: the pinned checkout
stays importable (the script needs its sibling `conversion/` package), while
`PYTHONPATH`, user site-packages and the working directory do not.

The converter reads a temporary view of the model directory, never the directory itself:
every file is a link to the original except `tokenizer_config.json`. A tokenizer saved by
this repo's transformers 5 lists its `extra_special_tokens`, which 4.57 cannot read, so in
the view they are moved to `additional_special_tokens`, where 4.57 expects them. A model
saved by transformers 4 passes through unchanged (decision 19).

Methods documented in the spec: `Q8_0`, `Q6_K`, `Q5_K_M`, `Q4_K_M`, `Q4_0`, `IQ4_NL`,
`Q3_K_M`, `Q2_K`. Any other llama-quantize type is passed through with a note.
Calibration-based methods (importance matrices, GPTQ/AWQ via LLM Compressor) are not
wired; decision 13 says what reopens them.

## Serving for evaluation

`quollity serve` starts `llama-server --jinja --no-webui` and prints the two environment
variables Inspect's `openai-api` provider reads. The model string is
`openai-api/llamacpp/<alias>`. Tool calling goes through llama.cpp's chat-template
handling; a model whose template has no tool-call format falls back to llama.cpp's
generic handler, and that fallback is part of what the evaluation measures. The server
writes `runs/serve/<port>.json` (pid, GGUF, model id) so `quollity perf` can find the
process to measure.

GPU: the pinned archive is the CPU build. A CUDA, Vulkan or ROCm build of the same
release is a different asset; change `pin.asset` in the spec (URL and sha256) and run
`--fetch-only` again. Nothing in `src/` changes.

## Not verified in the sandbox

On 2026-11-13 the session that wrote this could download and checksum the archive but
was not permitted to execute the fetched binaries or the converter. The end-to-end chain
(fetch, convert SmolLM2-135M-Instruct, Q8_0, record) is `tests/test_quantise.py
::test_quantise_end_to_end`, opt-in with `QUOLLITY_RUN_SLOW=1`; run it once on a machine
that may execute them and record the outcome here.
