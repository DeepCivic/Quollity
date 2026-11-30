# Performance and energy

`quollity perf` runs GenAI-Perf against a served model and records the review's minimum
measures on one MLflow run, with energy and server memory sampled alongside (decision 14).
`quollity energy` says which energy instruments this machine exposes and how to open them.

```sh
uv run quollity energy                                          # what can be measured here
uv run quollity serve --model-id <quantised model id> --alias <name>-q8     # foreground
# in another shell:
uv run quollity perf --port 8080 --concurrency 1 --requests 20
uv run quollity perf --port 8080 --concurrency 4 --requests 40
```

With a `quollity serve` instance on the port, the model alias, LoggedModel id, server pid and
tokenizer (the quantised model's source directory) are read from `runs/serve/<port>.json`.
Against any other OpenAI-compatible endpoint pass `--url`, `--model` and `--tokenizer`.

## What is recorded

| Review measure | Where | Name |
| :--- | :--- | :--- |
| Task success rate | evaluation run | `eval.<scorer>.rate`, `eval.successful_tasks` |
| TTFT | perf run | `perf.ttft_ms_{avg,p50,p95,p99}` |
| Inter-token latency | perf run | `perf.itl_ms_{avg,p50,p95,p99}` |
| Throughput | perf run | `perf.output_token_throughput_tps_avg`, `perf.request_throughput_rps_avg` |
| P95 latency | perf run | `perf.request_latency_ms_p95` |
| Peak memory | perf run | `resource.server_peak_rss_bytes` (the server process, weights included) |
| Joules per generated token | perf run | `perf.joules_per_output_token` |
| Joules per successful task | evaluation run | `eval.joules_per_successful_task` |

The perf run (experiment `perf`) also carries the execution conditions, the GenAI-Perf
pin and arguments as params, `quollity.model_id` when the server was started from a
LoggedModel, and GenAI-Perf's own export plus `energy_samples.json` under `perf/`.

Joules per successful task lives on the evaluation run because success is defined there:
`quollity eval` samples energy across the whole evaluation and divides by the samples no
scorer failed. Tokens, tool calls and seconds per successful task are recorded the same
way and need no instrument.

## Energy: what the number is

RAPL package counters under `/sys/class/powercap` are the one CPU instrument wired. The
figure is whole-package energy over the sampled window: the model server, the harness,
and anything else the machine was doing. Run on a quiet machine, and compare runs from the
same machine only. NVML GPU energy is read when `pynvml` happens to be importable; it is
not a dependency while the milestone is CPU-only.

When no instrument is readable the run is tagged `quollity.energy_measured=false` and no
joule metric is written. It is never recorded as zero (decision 5). RAPL is root-only on
most distributions; `quollity energy` prints the `chmod` and the udev rule that open it.

## The pin

`genai-perf==0.0.16` is installed by `quollity perf` on first use as an isolated uv tool
under `.tools/` (decision 11 pattern). It never enters `.venv/`. The wheel bundles
`perf_analyzer` for Linux x86_64 only.

## Not verified end to end

`tests/test_perf.py` proves the sampler arithmetic against a fake sysfs, the export parser
against a recorded GenAI-Perf export, and the MLflow record. The run of the real
GenAI-Perf binary against a stub endpoint is opt-in (`QUOLLITY_RUN_SLOW=1`), and no run
against a real `llama-server` is recorded in this repository yet.
