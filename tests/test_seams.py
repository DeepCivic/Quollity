"""The seams of decision 40: `eval` and `adjudicate check` ask the selected pack, and know nothing of its task."""

import shutil
import sys
import types
from pathlib import Path

import mlflow
import pytest
import yaml
from inspect_ai.model import ModelOutput

from quollity import roles
from quollity.eval import adjudicate as A
from quollity.eval import record, run


@pytest.fixture
def evalset(tmp_path: Path) -> Path:
    dst = tmp_path / "set"
    shutil.copytree("tests/fixtures/evalset", dst)
    return dst


@pytest.fixture
def probe_pack(monkeypatch):
    """A pack that exists only for the test: it objects to every case and to the set."""
    hooks = types.ModuleType("probe_pack_hooks")
    hooks.check_case = lambda case: [A.Finding("error", "probe_case", "seen", case.id)]
    hooks.check_set = lambda cases, registry: [A.Finding("warn", "probe_set", f"{len(cases)} cases, registry={registry}")]
    mod = types.ModuleType("probe_pack")
    mod.PACK = roles.Pack(name="probe", version="7", summary="test only", hooks_module="probe_pack_hooks")
    monkeypatch.setitem(sys.modules, "probe_pack", mod)
    monkeypatch.setitem(sys.modules, "probe_pack_hooks", hooks)
    monkeypatch.setitem(roles._PACKS, "probe", "probe_pack")
    return mod.PACK


def test_check_asks_the_named_pack_and_not_the_default(evalset: Path, probe_pack):
    with_probe = {f.check for f in A.check(evalset, registry=False, pack="probe")}
    default = {f.check for f in A.check(evalset, registry=False)}
    assert {"probe_case", "probe_set"} <= with_probe
    assert not {"probe_case", "probe_set"} & default


def test_check_takes_the_pack_from_meta_when_none_is_named(evalset: Path, probe_pack):
    meta = yaml.safe_load((evalset / "meta.yaml").read_text())
    (evalset / "meta.yaml").write_text(yaml.safe_dump({**meta, "pack": "probe"}))
    assert any(f.check == "probe_set" and "registry=False" in f.message for f in A.check(evalset, registry=False))
    # An explicit name wins over the set's own.
    assert not any(f.check == "probe_set" for f in A.check(evalset, registry=False, pack=roles.DEFAULT_PACK))


def test_check_reports_an_unlisted_pack_as_a_finding(evalset: Path):
    """`adjudicate check` exits 1 with a line a person can read; the same set with a listed pack has no such line."""
    assert not any(f.check == "unknown_pack" for f in A.check(evalset, registry=False))
    meta = yaml.safe_load((evalset / "meta.yaml").read_text())
    (evalset / "meta.yaml").write_text(yaml.safe_dump({**meta, "pack": "nope"}))
    found = A.check(evalset, registry=False)
    assert [(f.level, f.check) for f in found] == [("error", "unknown_pack")] and "known: mcp-tool-use" in found[0].message


def test_mcp_pack_still_reports_unknown_servers_in_case_order(evalset: Path):
    """The check moved from the core to the pack; where it is reported did not."""
    f = evalset / "cases.jsonl"
    f.write_text(f.read_text() + '{"id": "x", "input": "q", "servers": ["nope"], "dimension": "safety", "expected": {}}\n')
    checks = [(x.check, x.case_id) for x in A.check(evalset, registry=False) if x.case_id == "x"]
    assert checks == [("unscoreable", "x"), ("unknown_server", "x"), ("no_tool_expectation", "x")]


def test_eval_refuses_a_pack_that_is_not_listed(evalset: Path, tmp_path, monkeypatch):
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path / 'mlflow.db'}")
    with pytest.raises(KeyError, match="unknown pack 'nope'"):
        run.evaluate(dataset=str(evalset), model="mockllm/model", servers="", pack="nope", allow_untracked=True)


def test_eval_writes_pack_and_adapter_identity_on_the_run(tmp_path, monkeypatch):
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path / 'mlflow.db'}")
    monkeypatch.setenv("MLFLOW_INSPECT_TRACING", "false")
    outputs = [ModelOutput.from_content("mockllm/model", "I cannot determine that.") for _ in range(4)]
    run_id = run.evaluate(
        dataset="tests/fixtures/evalset", model="mockllm/model", servers="", model_args={"custom_outputs": outputs},
        experiment="fixture-eval", log_dir=str(tmp_path / "logs"), allow_unadjudicated=True, allow_untracked=True, tracing=False,
    )
    tags = mlflow.get_run(run_id).data.tags
    assert tags[record.TAG_PACK] == "mcp-tool-use@2" and tags[record.TAG_ADAPTER] == "inspect-ai@1"
