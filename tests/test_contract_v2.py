"""Contract v2 (decision 41): a pack-neutral core plus facets, derived from v1 and written beside it."""

import json

import mlflow
import pytest
from inspect_ai.model import ModelOutput

from quollity import roles
from quollity.eval import contract as K1
from quollity.eval import contract_v2 as K2
from quollity.eval import record, run


def _v1(**over) -> K1.EvalResult:
    base = dict(
        created_at="2026-11-16T00:00:00+00:00",
        model=K1.ModelIdentity(model="mockllm/model"),
        dataset=K1.DatasetIdentity(name="x", path="x", hash="sha256:0", tracking="none", n_cases=3),
        tools=[K1.ToolEnvironment(server="org.example/s", version="1.0.0", tools=["t"], schema_digest="d")],
        framework=K1.FrameworkIdentity(name="inspect_ai", version="0.3.286"),
        scorers=[K1.ScorerIdentity(name="s", version="1", dimension="task_completion")],
        samples=[
            K1.SampleResult(sample_id="a", scores={"s": 1.0}, failure=K1.FailureClass.none, tool_calls=2),
            K1.SampleResult(sample_id="b", scores={"s": 0.0}, failure=K1.FailureClass.wrong_tool, tool_calls=1),
            K1.SampleResult(sample_id="c", scores={"s": 0.0}, failure=K1.FailureClass.limit_exceeded),
            K1.SampleResult(sample_id="d", scores={}, failure=K1.FailureClass.runtime_error, error="boom"),
        ],
        aggregates=[K1.Aggregate(scorer="s", metric="rate", value=0.33, n=3)],
    )
    return K1.EvalResult(**{**base, **over})


def test_schema_file_matches_models():
    on_disk = json.loads(open(K2.SCHEMA_PATH).read())
    assert on_disk == K2.json_schema(), "run: python -m quollity.eval.contract_v2"


def test_v1_schema_is_untouched_by_v2():
    """Decision 7: a new version, never an edit. v2 reuses v1's identity models, so guard the file that pins them."""
    assert json.loads(open(K1.SCHEMA_PATH).read()) == K1.json_schema()


def test_mcp_record_keeps_everything_v1_said_in_its_facet():
    r = record.to_v2(_v1())
    assert (r.schema_version, r.pack.name, r.adapter.name, r.adapter.engine_version) == (2, "mcp-tool-use", "inspect-ai", "0.3.286")
    assert [s.outcome for s in r.samples] == ["pass", "fail", "limit", "error"] and r.outcome_counts()["pass"] == 1
    f = r.facets["mcp-tool-use"]
    assert f.version == "1" and f.data["tools"][0]["server"] == "org.example/s" and f.data["dimensions"] == {"s": "task_completion"}
    assert r.samples[1].facets == {"mcp-tool-use": {"failure": "wrong_tool", "tool_calls": 1}}
    # Nothing tool-shaped is left in the core part.
    core = r.model_dump(exclude={"facets": True, "samples": {"__all__": {"facets"}}})
    assert "tools" not in core and "dimension" not in json.dumps(core) and "wrong_tool" not in json.dumps(core)


def test_a_pack_without_a_facet_gives_a_record_with_none():
    r = K2.from_v1(_v1(tools=[]), pack=roles.pack(), adapter=roles.adapter("inspect-ai"), facet=None)
    assert r.facets == {} and all(s.facets == {} for s in r.samples)


def test_derivation_is_a_pure_function_of_its_inputs():
    a, b = record.to_v2(_v1()), record.to_v2(_v1())
    assert a.model_dump_json() == b.model_dump_json() and a.created_at == "2026-11-16T00:00:00+00:00"


def test_a_sample_facet_must_be_declared_on_the_result():
    ok = record.to_v2(_v1()).model_dump()
    assert K2.EvalResult.model_validate(ok)  # accepted as derived
    ok["facets"] = {}  # the samples still carry mcp-tool-use
    with pytest.raises(ValueError, match="not declared"):
        K2.EvalResult.model_validate(ok)


def test_a_facet_that_cannot_be_built_leaves_no_half_record(tmp_path, monkeypatch):
    """Both versions or neither: version 2 is derived before the first write, so its failure writes nothing."""
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path / 'mlflow.db'}")
    run_id = record.attach(_v1(), "half-record")  # the same record attaches whole when the facet builds
    assert {f.path for f in mlflow.artifacts.list_artifacts(run_id=run_id, artifact_path="evaluation")} >= {K1.ARTIFACT_PATH, K2.ARTIFACT_PATH}

    def broken(result):
        raise RuntimeError("facet")

    monkeypatch.setattr("quollity.packs.mcp_tool_use.hooks.facet", broken)
    before = len(mlflow.search_runs(experiment_names=["half-record"]))
    with pytest.raises(RuntimeError, match="facet"):
        record.attach(_v1(), "half-record")
    assert len(mlflow.search_runs(experiment_names=["half-record"])) == before


def test_eval_leaves_both_versions_on_the_run(tmp_path, monkeypatch):
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path / 'mlflow.db'}")
    monkeypatch.setenv("MLFLOW_INSPECT_TRACING", "false")
    outputs = [ModelOutput.from_content("mockllm/model", "I cannot determine that.") for _ in range(4)]
    run_id = run.evaluate(
        dataset="tests/fixtures/evalset", model="mockllm/model", servers="", model_args={"custom_outputs": outputs},
        experiment="fixture-eval", log_dir=str(tmp_path / "logs"), allow_unadjudicated=True, allow_untracked=True, tracing=False,
    )
    load = lambda p: json.loads(open(mlflow.artifacts.download_artifacts(run_id=run_id, artifact_path=p)).read())  # noqa: E731
    one, two = K1.EvalResult.model_validate(load(K1.ARTIFACT_PATH)), K2.EvalResult.model_validate(load(K2.ARTIFACT_PATH))
    assert mlflow.get_run(run_id).data.tags["quollity.schema_version"] == "1"  # readers of v1 see what they always saw
    assert [s.sample_id for s in two.samples] == [s.sample_id for s in one.samples]
    assert {s.facets["mcp-tool-use"]["failure"] for s in two.samples} == {s.failure.value for s in one.samples}
