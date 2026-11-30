"""Energy sampling against a fake sysfs, the GenAI-Perf export parser, and the perf record."""

import json
import os
import shutil
import threading
from pathlib import Path

import mlflow
import pytest

from quollity import provenance
from quollity.perf import bench, energy, genai_perf

FIXTURE = Path("tests/fixtures/perf/profile_export_genai_perf.json")


def _fake_rapl(tmp_path: Path, monkeypatch, start_uj: int = 1_000_000, max_range: int = 10_000_000) -> Path:
    dom = tmp_path / "powercap" / "intel-rapl:0"
    dom.mkdir(parents=True)
    (dom / "energy_uj").write_text(str(start_uj))
    (dom / "max_energy_range_uj").write_text(str(max_range))
    (dom / "name").write_text("package-0")
    monkeypatch.setattr(provenance, "_RAPL_ROOT", tmp_path / "powercap")
    return dom


def test_sampler_integrates_rapl_and_handles_wrap(tmp_path: Path, monkeypatch):
    dom = _fake_rapl(tmp_path, monkeypatch, start_uj=9_500_000)
    s = energy.EnergySampler(interval=0.05).start()
    (dom / "energy_uj").write_text(str(200_000))  # wrapped past max_energy_range_uj
    s.stop()
    assert s.measured and s.instrument == "rapl"
    assert abs(s.joules - (200_000 + 10_000_000 - 9_500_000) / 1e6) < 1e-9
    assert "resource.energy_joules" in s.metrics() and s.tags()["quollity.energy_measured"] == "true"


def test_sampler_reports_not_measured_without_an_instrument(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(provenance, "_RAPL_ROOT", tmp_path / "nowhere")
    with energy.EnergySampler(interval=0.05, pid=os.getpid()) as s:
        pass
    assert not s.measured and s.joules is None and s.tags() == {"quollity.energy_measured": "false", "quollity.energy_instrument": "none"}
    assert s.peak_rss_bytes and s.peak_rss_bytes > 0  # our own process, from /proc


# Root reads a mode-000 file, so "present, not readable" cannot be staged as uid 0.
@pytest.mark.skipif(os.geteuid() == 0, reason="not applicable as root: permission bits do not bind")
def test_instrument_report_names_a_fix(tmp_path: Path, monkeypatch):
    dom = _fake_rapl(tmp_path, monkeypatch)
    (dom / "energy_uj").chmod(0o000)
    try:
        inst = energy.rapl_instrument()
        assert inst.present and not inst.readable and "chmod o+r" in (inst.fix or "")
    finally:
        (dom / "energy_uj").chmod(0o644)
    assert "rapl" in energy.report()


def test_parse_export_flattens_the_stats():
    metrics, config = genai_perf.parse_export(FIXTURE)
    assert metrics["perf.request_count_avg"] == 6.0 and metrics["perf.isl_tokens_avg"] == 32.0
    assert {"perf.ttft_ms_avg", "perf.ttft_ms_p95", "perf.itl_ms_p99", "perf.request_latency_ms_p95", "perf.output_token_throughput_tps_avg"} <= set(metrics)
    assert config["endpoint"]["type"] == "chat"


def test_bench_records_a_run_with_cost_per_token(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path / 'mlflow.db'}")
    dom = _fake_rapl(tmp_path, monkeypatch, start_uj=0)

    def fake_profile(cmd, artifact_dir: Path) -> Path:
        (dom / "energy_uj").write_text(str(2_940_000))  # 2.94 J over 6 requests x 49 tokens
        dst = artifact_dir / "stub" / genai_perf.EXPORT_FILE
        dst.parent.mkdir(parents=True)
        shutil.copy(FIXTURE, dst)
        return dst

    monkeypatch.setattr(genai_perf, "run_profile", fake_profile)
    run_id = bench.bench(
        url="http://127.0.0.1:1", port=1, model="stub", tokenizer="gpt2", mlflow_model_id=None, server_pid=os.getpid(),
        concurrency=1, requests=6, warmup=1, isl=32, osl=16, streaming=True, seed=0, experiment="fixture-perf",
        artifact_dir=str(tmp_path / "art"),
    )
    r = mlflow.get_run(run_id)
    m = r.data.metrics
    assert m["perf.ttft_ms_avg"] > 0 and m["resource.server_peak_rss_bytes"] > 0
    assert abs(m["perf.joules_per_output_token"] - 2.94 / (6 * 49)) < 1e-9
    assert r.data.tags["quollity.energy_instrument"] == "rapl" and r.data.params["tool"] == genai_perf.PIN
    names = {a.path for a in mlflow.MlflowClient().list_artifacts(run_id, "perf")}
    assert "perf/energy_samples.json" in names and f"perf/{genai_perf.EXPORT_FILE}" in names


def test_eval_record_carries_resource_and_cost_metrics(tmp_path: Path, monkeypatch):
    """The offline eval now logs resource.* and eval.*_per_successful_task on the run."""
    from inspect_ai.model import ModelOutput

    from quollity.eval import run

    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path / 'mlflow.db'}")
    monkeypatch.setattr(provenance, "_RAPL_ROOT", tmp_path / "nowhere")
    outputs = [ModelOutput.from_content("mockllm/model", "I cannot determine that.") for _ in range(4)]
    run_id = run.evaluate(dataset="tests/fixtures/evalset", model="mockllm/model", servers="", model_args={"custom_outputs": outputs},
                          experiment="fixture-eval", log_dir=str(tmp_path / "logs"), allow_unadjudicated=True, allow_untracked=True, tracing=False)
    r = mlflow.get_run(run_id)
    m = r.data.metrics
    assert m["eval.successful_tasks"] == 1.0 and m["eval.samples"] == 3.0 and "eval.tokens_per_successful_task" in m
    assert "resource.wall_seconds" in m and "eval.joules_per_successful_task" not in m
    assert r.data.tags["quollity.energy_measured"] == "false"


@pytest.mark.skipif(os.environ.get("QUOLLITY_RUN_SLOW") != "1", reason="set QUOLLITY_RUN_SLOW=1; installs genai-perf into .tools and downloads the gpt2 tokenizer")
def test_genai_perf_against_a_stub_endpoint(tmp_path: Path, monkeypatch):
    import uvicorn

    from tests.fixtures.perf.stub_openai import app

    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path / 'mlflow.db'}")
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=8733, log_level="warning"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    import time

    for _ in range(50):
        if server.started:
            break
        time.sleep(0.1)
    try:
        run_id = bench.bench(url="http://127.0.0.1:8733", port=8733, model="stub", tokenizer="gpt2", mlflow_model_id=None, server_pid=os.getpid(),
                             concurrency=1, requests=6, warmup=1, isl=32, osl=16, streaming=True, seed=0, experiment="fixture-perf",
                             artifact_dir=str(tmp_path / "art"))
    finally:
        server.should_exit = True
        t.join(timeout=10)
    assert mlflow.get_run(run_id).data.metrics["perf.request_count_avg"] == 6.0
