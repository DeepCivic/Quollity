"""The brief's test: a second pack, not about tools, added without changing the core (decision 43).

The pack is tests/fixtures/packs/exact_answer. The first test is the claim; the last is the
list of places where the core still spoke MCP to it. That list is pinned so that fixing
one shows up here as a failing assertion to delete, not as silence.
"""

import json
from pathlib import Path

import mlflow
import pytest
from inspect_ai.model import ModelOutput

from quollity import bundle, roles
from quollity.eval import adjudicate as A
from quollity.eval import contract as K1
from quollity.eval import contract_v2 as K2
from quollity.eval import record, run

SET = "tests/fixtures/answerset"


@pytest.fixture
def listed(monkeypatch):
    """List the pack as roles.py would: one name, one module. The only thing a real pack adds outside itself."""
    monkeypatch.setitem(roles._PACKS, "exact-answer", "tests.fixtures.packs.exact_answer")
    return roles.pack("exact-answer")


@pytest.fixture
def run_id(listed, tmp_path: Path, monkeypatch) -> str:
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path / 'mlflow.db'}")
    monkeypatch.setenv("MLFLOW_INSPECT_TRACING", "false")
    answers = ["Canberra", "The answer is 41.", "green"]  # the second is wrong
    outputs = [ModelOutput.from_content("mockllm/model", a) for a in answers]
    # No --pack: the set's meta.yaml names it. --servers is left at its MCP default on purpose, and
    # allow_unadjudicated is not passed although the set is unreviewed (see the last test, item 6).
    return run.evaluate(dataset=SET, model="mockllm/model", model_args={"custom_outputs": outputs}, experiment="second-pack",
                        log_dir=str(tmp_path / "logs"), allow_untracked=True, tracing=False)


def _load(run_id: str, path: str) -> dict:
    return json.loads(open(mlflow.artifacts.download_artifacts(run_id=run_id, artifact_path=path)).read())


def test_a_non_tool_pack_runs_and_is_recorded_under_its_own_name(run_id: str):
    tags = mlflow.get_run(run_id).data.tags
    assert tags[record.TAG_PACK] == "exact-answer@1" and tags[record.TAG_ADAPTER] == "inspect-ai@1"
    two = K2.EvalResult.model_validate(_load(run_id, K2.ARTIFACT_PATH))
    assert two.pack.name == "exact-answer" and two.facets == {} and all(s.facets == {} for s in two.samples)
    assert {s.sample_id: s.outcome for s in two.samples} == {"capital-001": "pass", "sum-001": "fail", "colour-001": "pass"}
    assert [s.name for s in two.scorers] == ["includes"]
    # Nothing of the first pack reached this record.
    assert "mcp" not in json.dumps(two.model_dump(exclude={"execution", "framework", "dataset"})).lower()


def test_its_run_bundles_and_verifies_like_any_other(run_id: str, tmp_path: Path):
    out = bundle.export(run_id, tmp_path / "b")
    assert bundle.verify(out) == [] and json.loads((out / "manifest.json").read_text())["pack"] == "exact-answer@1"


def test_check_applies_its_rule_and_none_of_the_tool_registry_checks(listed, tmp_path: Path):
    ok = {f.check for f in A.check(SET)}
    assert not ok & {"no_answer", "unknown_server", "unknown_tool", "registry"}
    assert not [f for f in A.check(SET) if f.level == "error"]
    bad = tmp_path / "cases.jsonl"
    bad.write_text('{"id": "x", "input": "q", "dimension": "recall", "expected": {"abstain": true}}\n')
    assert ("no_answer", "x") in {(f.check, f.case_id) for f in A.check(bad, pack="exact-answer")}


def test_where_the_core_still_speaks_mcp_to_a_second_pack(run_id: str, listed):
    """The real coupling list (treatment 8). Each assertion is a known wart, not a wanted behaviour."""
    one = K1.EvalResult.model_validate(_load(run_id, K1.ARTIFACT_PATH))
    tags = mlflow.get_run(run_id).data.tags
    # 1. v1 has no word for a plain wrong answer: the failed sample is "unclassified", a tool-use failure class.
    assert {s.sample_id: s.failure.value for s in one.samples}["sum-001"] == "unclassified"
    # 2. v1 makes the scorer name a tool-use dimension.
    assert one.scorers[0].dimension == "task_completion"
    # 3. The run is tagged with a tool list it never had.
    assert tags["quollity.tools"] == "none"
    # 4. adjudicate check warns about a scorer this pack does not have.
    assert any(f.check == "coverage" and "abstention scorer" in f.message for f in A.check(SET))
    # 5. The case file's shape is the first pack's: tool expectations are accepted on a case no tool will see.
    from quollity.eval import cases as C

    assert {"tools", "allowed_tools", "forbidden_tools", "arguments"} <= set(C.Expected.model_fields) and "servers" in C.Case.model_fields
    # 6. The refusal of an unreviewed set (decision 8) lives inside the first pack's task. This set says
    #    adjudicated: false, the run above did not pass allow_unadjudicated, and it ran.
    assert C.is_adjudicated(SET, C.load_cases(SET)) is False and one.dataset.adjudicated is False
