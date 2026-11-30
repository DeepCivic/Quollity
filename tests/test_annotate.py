"""Reviewer annotations: appended to the run, never to the contract; a wrong case reopens its set."""

import json

import mlflow
import pytest

from quollity.eval import adjudicate, annotate
from quollity.eval import cases as C
from quollity.eval.compare import load_result
from tests.fixtures import record


@pytest.fixture()
def seeded(tmp_path, monkeypatch):
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path / 'mlflow.db'}")
    return record.seed(tmp_path), tmp_path


def _failed(run_id: str) -> str:
    return next(s.sample_id for s in load_result(run_id).samples if s.failure.value != "none")


def test_annotations_append_and_leave_the_contract_alone(seeded):
    ids, _ = seeded
    run_id = ids["eval_base"]
    before = load_result(run_id).model_dump_json()
    sid = _failed(run_id)
    annotate.annotate(run_id, sid, judgement="agree", reviewer="r1")
    e = annotate.annotate(run_id, sid, judgement="scorer_wrong", reviewer="r2", note="answer was right")
    assert e["recorded_failure"] != "none" and e["case_set"] is None and e["trace"] is None
    entries = annotate.load(run_id)
    assert [x["judgement"] for x in entries] == ["agree", "scorer_wrong"]
    assert annotate.summary(entries) == {"scorer_wrong": 1}  # the later judgement stands
    assert mlflow.get_run(run_id).data.tags[annotate.TAG_COUNT] == "2"
    assert load_result(run_id).model_dump_json() == before


def test_case_wrong_reopens_an_adjudicated_set(seeded):
    ids, tmp = seeded
    set_dir = tmp / "evalsets" / "fixture-set"
    adjudicate.apply_verdicts(set_dir, [{"id": c.id, "verdict": "accept"} for c in C.load_cases(set_dir)], "r1")
    adjudicate.finalise(set_dir, "r1")
    assert C.read_meta(set_dir)["adjudicated"] is True
    sid = _failed(ids["eval_q4"])
    e = annotate.annotate(ids["eval_q4"], sid, judgement="case_wrong", reviewer="r2", note="expected answer is stale")
    assert e["case_set"] == "flagged"
    st = adjudicate.status(set_dir)
    assert st.flagged_ids == [sid] and st.complete is False and C.read_meta(set_dir)["adjudicated"] is False
    flagged = next(c for c in C.load_cases(set_dir) if c.id == sid)
    assert ids["eval_q4"] in flagged.metadata["adjudication"]["flags"][0]["note"]


def test_case_wrong_says_so_when_the_set_is_gone(seeded):
    ids, tmp = seeded
    (tmp / "evalsets" / "fixture-set" / "cases.jsonl").rename(tmp / "moved.jsonl")
    e = annotate.annotate(ids["eval_base"], _failed(ids["eval_base"]), judgement="case_wrong", reviewer="r")
    assert e["case_set"] in ("set_not_found", "set_unreadable", "case_not_in_set") and e["case_set"] != "flagged"


def test_unknown_sample_and_judgement_are_refused(seeded):
    ids, _ = seeded
    with pytest.raises(KeyError):
        annotate.annotate(ids["eval_base"], "no-such-sample", judgement="agree", reviewer="r")
    with pytest.raises(ValueError):
        annotate.annotate(ids["eval_base"], "lookup-001", judgement="fine", reviewer="r")  # type: ignore[arg-type]
    assert annotate.load(ids["eval_base"]) == []


def test_judgement_is_logged_on_the_trace_when_one_is_named(seeded):
    ids, _ = seeded
    mlflow.set_experiment("fixture-eval")
    with mlflow.start_span("sample") as span:
        trace_id = span.trace_id
    mlflow.flush_trace_async_logging()
    e = annotate.annotate(ids["eval_base"], _failed(ids["eval_base"]), judgement="agree", reviewer="r1", note="checked", trace_id=trace_id)
    assert e["trace"] == trace_id
    found = [a for a in mlflow.get_trace(trace_id).info.assessments if a.name == "quollity.review"]
    assert len(found) == 1 and found[0].value == "agree" and found[0].source.source_id == "r1"


def test_annotate_cli_lists_what_was_added(seeded, capsys):
    ids, _ = seeded
    from quollity import cli

    sid = _failed(ids["eval_base"])
    assert cli.main(["annotate", "add", ids["eval_base"], sid, "--judgement", "agree", "--reviewer", "r"]) == 0
    capsys.readouterr()
    assert cli.main(["annotate", "list", ids["eval_base"]]) == 0
    assert json.loads(capsys.readouterr().out)["summary"] == {"agree": 1}
