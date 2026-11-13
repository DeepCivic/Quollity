"""Harness wiring without a real model or tool server: Inspect's mock model, no servers."""

import json

import mlflow
from inspect_ai.model import ModelOutput

from mlops.eval import run
from mlops.eval.contract import ARTIFACT_PATH, EvalResult


def test_eval_offline_leaves_contract_on_run(tmp_path, monkeypatch):
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path / 'mlflow.db'}")
    monkeypatch.setenv("MLFLOW_INSPECT_TRACING", "false")
    outputs = [
        ModelOutput.for_tool_call("mockllm/model", "submit", {"answer": "I cannot determine that with the tools I have."})
        for _ in range(4)
    ]
    run_id = run.evaluate(
        dataset="tests/fixtures/evalset", model="mockllm/model", servers="", model_args={"custom_outputs": outputs},
        experiment="fixture-eval", log_dir=str(tmp_path / "logs"), allow_unadjudicated=True, allow_untracked=True,
        tracing=False,
    )
    r = mlflow.get_run(run_id)
    t = r.data.tags
    assert t["mlops.schema_version"] == "1" and t["mlops.dataset.tracking"] == "none" and t["mlops.tools"] == "none"
    local = mlflow.artifacts.download_artifacts(run_id=run_id, artifact_path=ARTIFACT_PATH)
    result = EvalResult.model_validate(json.loads(open(local).read()))
    by_id = {s.sample_id: s for s in result.samples}
    assert by_id["abstain-001"].failure.value == "none" and by_id["abstain-001"].scores["abstention"] == 1.0
    assert by_id["complete-001"].failure.value == "incomplete" and by_id["complete-001"].scores["task_completion"] == 0.0
    assert by_id["complete-001"].scores["abstention"] == "n/a"
    assert {a.metric for a in result.aggregates} >= {"rate", "n_applicable"}
    assert "eval.abstention.rate" in r.data.metrics
