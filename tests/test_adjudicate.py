"""Verdicts live in the set; `finalise` is what makes `quollity eval` accept it."""

import json
import shutil
from pathlib import Path

import pytest
import yaml

from quollity.eval import adjudicate as A
from quollity.eval import cases as C


@pytest.fixture
def evalset(tmp_path: Path) -> Path:
    dst = tmp_path / "set"
    shutil.copytree("tests/fixtures/evalset", dst)
    return dst


def test_check_reports_structure_without_registry(evalset: Path):
    bad = evalset / "cases.jsonl"
    bad.write_text(bad.read_text() + json.dumps({"id": "x", "input": "q", "servers": ["nope"], "dimension": "safety", "expected": {}}) + "\n")
    findings = A.check(evalset, registry=False)
    checks = {(f.check, f.case_id) for f in findings if f.level == "error"}
    assert ("unscoreable", "x") in checks and ("unknown_server", "x") in checks
    assert any(f.check == "coverage" and "abstention cases: 1/4" in f.message for f in findings)


def test_verdicts_then_finalise_marks_set_adjudicated(evalset: Path):
    assert C.is_adjudicated(evalset, C.load_cases(evalset)) is False
    st = A.apply_verdicts(evalset, [{"id": "abstain-001", "verdict": "accept"}, {"id": "complete-001", "verdict": "reject", "note": "fixture"}], reviewer="r1")
    assert st.n_accepted == 1 and st.n_rejected == 1 and st.n_pending == 1 and not st.complete
    assert [json.loads(l)["id"] for l in (evalset / A.REJECTED_FILE).read_text().splitlines()] == ["complete-001"]
    with pytest.raises(ValueError):
        A.finalise(evalset, "r1")
    A.apply_verdicts(evalset, [{"id": "validate-001", "verdict": "edit", "expected": {"tools": ["validate_lei"], "answer": "valid"}}], reviewer="r1")
    st = A.finalise(evalset, "r1")
    assert st.complete and st.meta_adjudicated is True
    meta = yaml.safe_load((evalset / "meta.yaml").read_text())
    assert meta["adjudication"]["n_accepted"] == 1 and meta["adjudication"]["n_edited"] == 1 and meta["adjudication"]["n_rejected"] == 1
    cases = {c.id: c for c in C.load_cases(evalset)}
    assert cases["validate-001"].expected.answer == "valid" and cases["validate-001"].adjudicated is True
    assert C.is_adjudicated(evalset, list(cases.values())) is True


def test_flag_reopens_a_finalised_set(evalset: Path):
    A.apply_verdicts(evalset, [{"id": i, "verdict": "accept"} for i in ("abstain-001", "complete-001", "validate-001")], reviewer="r1")
    A.finalise(evalset, "r1")
    st = A.apply_verdicts(evalset, [{"id": "complete-001", "verdict": "flag", "note": "answer looks wrong"}], reviewer="r2")
    assert st.meta_adjudicated is False and st.flagged_ids == ["complete-001"] and not st.complete
    case = {c.id: c for c in C.load_cases(evalset)}["complete-001"]
    assert case.adjudicated is False and case.metadata["adjudication"]["flags"][0]["note"] == "answer looks wrong"


def test_unknown_id_writes_nothing(evalset: Path):
    before = (evalset / "cases.jsonl").read_text()
    with pytest.raises(KeyError):
        A.apply_verdicts(evalset, [{"id": "ghost", "verdict": "accept"}], reviewer="r1")
    assert (evalset / "cases.jsonl").read_text() == before


def test_sft_check_flags_bad_lines(tmp_path: Path):
    f = tmp_path / "train.jsonl"
    f.write_text('{"messages": [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "yo"}]}\n'
                 '{"messages": [{"role": "user", "content": "hi"}]}\n' 'not json\n')
    checks = [(x.level, x.check) for x in A.check_sft(f)]
    assert ("error", "json") in checks and ("warn", "roles") in checks
