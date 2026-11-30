import json
from pathlib import Path

import yaml
from inspect_ai.model import ModelOutput

from quollity.eval import generate


def test_parse_cases_keeps_valid_lines_and_reports_the_rest():
    text = '```json\n{"id": "a", "input": "q", "dimension": "abstention", "expected": {"abstain": true}}\nnot json\n{"id": "a", "input": "dup", "dimension": "x", "expected": {}}\n```'
    valid, rejected = generate.parse_cases(text)
    assert [c.id for c in valid] == ["a"] and valid[0].adjudicated is False
    assert [r[0] for r in rejected] == [3, 4]


def test_generate_writes_unadjudicated_set_with_meta(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path / 'mlflow.db'}")
    prompt = tmp_path / "prompt.txt"
    prompt.write_text("Write tool-use cases.")
    canned = '{"id": "g-1", "input": "q1", "dimension": "task_completion", "expected": {"answer": "x"}}\n'
    out = generate.generate(
        prompt_file=str(prompt), servers="", out=str(tmp_path / "set"), model="mockllm/model", n=1,
        model_args={"custom_outputs": [ModelOutput.from_content("mockllm/model", canned)]},
    )
    cases = [json.loads(l) for l in (out / "cases.jsonl").read_text().splitlines()]
    meta = yaml.safe_load((out / "meta.yaml").read_text())
    assert cases[0]["id"] == "g-1" and cases[0]["adjudicated"] is False
    assert meta["adjudicated"] is False and meta["generator"]["n_valid"] == 1 and len(meta["generator"]["prompt_sha256"]) == 64
