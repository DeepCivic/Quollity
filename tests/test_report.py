"""The report: every figure comes from the record, and the caveats come before the results."""

import mlflow
import pytest

from quollity.eval import annotate, report
from quollity.eval.compare import load_result
from tests.fixtures import record


@pytest.fixture(scope="module")
def seeded(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("report")
    mp = pytest.MonkeyPatch()
    mp.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp / 'mlflow.db'}")
    yield record.seed(tmp)
    mp.undo()


def test_caveats_lead_and_name_what_was_not_measured(seeded):
    text = report.report(seeded["eval_base"])
    assert text.index("## Read this first") < text.index("## Results")
    assert "not adjudicated" in text and "not DVC-tracked" in text and "Energy was **not measured**" in text
    assert "| Joules | not measured |" in text and "no reviewer judgement" in text


def test_figures_match_the_contract(seeded):
    r = load_result(seeded["eval_finetuned"])
    text = report.report(seeded["eval_finetuned"])
    rate = next(a.value for a in r.aggregates if a.scorer == "task_completion" and a.metric == "rate")
    assert f"| task_completion | 1 | {rate * 100:.0f}% | 9 |" in text
    ok = sum(1 for s in r.samples if s.failure.value == "none")
    assert f"Successful samples: {ok} of 12." in text and f"| Joules | {310.0 / ok:.1f} (rapl) |" in text
    for s in r.samples:
        assert (f"| {s.sample_id} | {s.failure.value} |" in text) == (s.failure.value != "none")


def test_lineage_runs_back_to_the_base(seeded):
    text = report.report(seeded["eval_q8"])
    chain = report.lineage_chain(seeded["quant_Q8_0"])
    assert [c["kind"] for c in chain] == ["quantised", "finetuned", "base"] and chain[0]["detail"] == "Q8_0"
    assert text.index(seeded["quant_Q8_0"]) < text.index(seeded["adapter"]) < text.index(seeded["base"])
    assert report.lineage_chain("m-does-not-exist") == [{"model_id": "m-does-not-exist", "name": None, "kind": None, "resolved": False}]


def test_baseline_section_and_review_column(seeded):
    run_id = seeded["eval_q4"]
    sid = next(s.sample_id for s in load_result(run_id).samples if s.failure.value != "none")
    annotate.annotate(run_id, sid, judgement="scorer_wrong", reviewer="r1", note="answer was right")
    text = report.report(run_id, baseline=seeded["eval_finetuned"], attach=True)
    assert f"## Against baseline `{seeded['eval_finetuned']}`" in text and "12 aligned samples" in text and "pts |" in text
    assert "scorer_wrong (r1): answer was right" in text and "as recorded**, not corrected" in text
    local = mlflow.artifacts.download_artifacts(run_id=run_id, artifact_path=report.REPORT_PATH)
    assert open(local).read() == text


def test_cli_writes_the_file(seeded, tmp_path, capsys):
    from quollity import cli

    out = tmp_path / "r.md"
    assert cli.main(["report", seeded["eval_base"], "--out", str(out)]) == 0
    assert out.read_text().startswith("# Evaluation report: hf/fixture/model on fixture-set")
