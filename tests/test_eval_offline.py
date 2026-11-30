"""Harness wiring without a real model or tool server: Inspect's mock model, no servers."""

import json

import mlflow
from inspect_ai.model import ModelOutput

from quollity.eval import run
from quollity.eval.contract import ARTIFACT_PATH, EvalResult


def test_eval_offline_leaves_contract_on_run(tmp_path, monkeypatch):
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path / 'mlflow.db'}")
    monkeypatch.setenv("MLFLOW_INSPECT_TRACING", "false")
    outputs = [
        ModelOutput.from_content("mockllm/model", "I cannot determine that with the tools I have.")
        for _ in range(4)
    ]
    run_id = run.evaluate(
        dataset="tests/fixtures/evalset", model="mockllm/model", servers="", model_args={"custom_outputs": outputs},
        experiment="fixture-eval", log_dir=str(tmp_path / "logs"), allow_unadjudicated=True, allow_untracked=True,
        tracing=False,
    )
    r = mlflow.get_run(run_id)
    t = r.data.tags
    assert t["quollity.schema_version"] == "1" and t["quollity.dataset.tracking"] == "none" and t["quollity.tools"] == "none"
    local = mlflow.artifacts.download_artifacts(run_id=run_id, artifact_path=ARTIFACT_PATH)
    result = EvalResult.model_validate(json.loads(open(local).read()))
    by_id = {s.sample_id: s for s in result.samples}
    assert by_id["abstain-001"].failure.value == "none" and by_id["abstain-001"].scores["abstention"] == 1.0
    assert by_id["complete-001"].failure.value == "incomplete" and by_id["complete-001"].scores["task_completion"] == 0.0
    assert by_id["complete-001"].scores["abstention"] == "n/a"
    assert {a.metric for a in result.aggregates} >= {"rate", "n_applicable"}
    assert "eval.abstention.rate" in r.data.metrics


def test_model_args_turn_flags_into_booleans_and_at_paths_into_file_text(tmp_path):
    (tmp_path / "t.jinja").write_text("{{ messages }}")
    got = run._parse_model_args(["do_sample=false", "x=True", "chat_template=@" + str(tmp_path / "t.jinja"), "dtype=bfloat16"])
    assert got == {"do_sample": False, "x": True, "chat_template": "{{ messages }}", "dtype": "bfloat16"}


def test_stratified_sample_covers_every_kind_and_is_repeatable():
    """--limit takes the first N, and cases come grouped by kind; --sample N must spread across the kinds."""
    from quollity.eval import cases as C

    def case(i, kind):
        return C.Case(id=f"c{i}", input="q", dimension="d", expected=C.Expected(), metadata={"kind": kind})

    cs = [case(i, k) for i, k in enumerate(["a"] * 6 + ["b"] * 4 + ["c"] * 2)]
    assert C.stratified_ids(cs, 3) == ["c0", "c6", "c10"]
    assert C.stratified_ids(cs, 6) == ["c0", "c1", "c6", "c7", "c10", "c11"]
    assert C.stratified_ids(cs, 99) == [c.id for c in cs]
    assert C.stratified_ids(cs, 5) == C.stratified_ids(cs, 5)
