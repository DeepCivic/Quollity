import json

from quollity.eval import contract


def test_schema_file_matches_models():
    on_disk = json.loads(open(contract.SCHEMA_PATH).read())
    assert on_disk == contract.json_schema(), "run: python -m quollity.eval.contract"


def test_failure_classes_are_closed_and_counted():
    r = contract.EvalResult(
        model=contract.ModelIdentity(model="mockllm/model"),
        dataset=contract.DatasetIdentity(name="x", path="x", hash="sha256:0", tracking="none", n_cases=2),
        tools=[], framework=contract.FrameworkIdentity(name="inspect_ai", version="0"),
        scorers=[contract.ScorerIdentity(name="s", version="1", dimension="task_completion")],
        samples=[
            contract.SampleResult(sample_id="1", scores={"s": 1.0}, failure=contract.FailureClass.none),
            contract.SampleResult(sample_id="2", scores={"s": 0.0}, failure=contract.FailureClass.wrong_tool),
        ],
        aggregates=[contract.Aggregate(scorer="s", metric="rate", value=0.5, n=2)],
    )
    assert r.failure_counts() == {"none": 1, "wrong_tool": 1} and r.schema_version == 1
