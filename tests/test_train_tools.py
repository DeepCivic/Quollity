"""Does the trainer keep tool use? (dataset plan, "Check the trainer handles tool calls".)

The fast tests prove the preflight on toy templates. The slow ones (QUOLLITY_RUN_SLOW=1; they download two
small models) run real tokenizers and a two-example TRL run on conversations made by `quollity dataset`.
"""

import json
import os
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from quollity import cli
from quollity.train import tooltemplate as T
from tests.fixtures.dataset import world as W

TOOLS = Path(__file__).parents[1] / "tools" / "mcp" / "schemas"
slow = pytest.mark.skipif(os.environ.get("QUOLLITY_RUN_SLOW") != "1", reason="set QUOLLITY_RUN_SLOW=1; downloads small models")

TINY_QWEN = "trl-internal-testing/tiny-Qwen2ForCausalLM-2.5"  # pragma: allowlist secret -- a Hugging Face model id, not a secret; random weights, Qwen2.5's template
SMOLLM = "HuggingFaceTB/SmolLM2-135M-Instruct"  # pragma: allowlist secret -- a Hugging Face model id, not a secret; the smoke fixture's model, no tool support in its template

EXAMPLE = {
    "messages": [
        {"role": "user", "content": "Is 41000000001 a valid ABN?"},
        {"role": "assistant", "content": "", "tool_calls": [{"type": "function", "function": {"name": "validate_abn", "arguments": {"abn": "41000000001"}}}]},
        {"role": "tool", "name": "validate_abn", "content": '{"valid": true, "reason": "ok"}'},
        {"role": "assistant", "content": "Yes, 41000000001 is a valid ABN."},
    ],
    "tools": [{"type": "function", "function": {"name": "validate_abn", "description": "Check an ABN", "parameters": {"type": "object", "properties": {"abn": {"type": "string"}}}}}],
}


def render_dropping_tools(msgs, tools):
    """What SmolLM2's template does: role and content only, so no tools list and an empty turn for a call."""
    return "".join(f"<|im_start|>{m['role']}\n{m.get('content') or ''}<|im_end|>\n" for m in msgs)


def render_keeping_tools(msgs, tools):
    head = "".join(f"<tool>{json.dumps(t)}</tool>\n" for t in tools or [])
    body = "".join(f"<|im_start|>{m['role']}\n{m.get('content') or ''}{json.dumps(m.get('tool_calls') or '')}<|im_end|>\n" for m in msgs)
    return head + body


def test_a_template_that_drops_tool_use_is_refused_with_what_it_dropped():
    lost = T.problems(render_dropping_tools, EXAMPLE)
    assert any("tool definition 'validate_abn'" in p for p in lost)
    assert any("ignores `tools`" in p for p in lost)
    assert any("tool call 'validate_abn'" in p for p in lost)
    with pytest.raises(T.ChatTemplateError, match="drops tool-use content"):
        T.preflight(render_dropping_tools, [EXAMPLE])


def render_keeping_tools_dropping_calls(msgs, tools):
    """What SmolLM3-3B's template does: tools list kept, assistant tool_calls rendered as an empty turn."""
    head = "".join(f"<tool>{json.dumps(t)}</tool>\n" for t in tools or [])
    return head + render_dropping_tools(msgs, tools)


def test_a_dropped_call_is_caught_even_when_its_name_and_arguments_appear_elsewhere():
    # The name is in the tools list and the argument in the user's request, so substring checks alone pass.
    assert "41000000001" in EXAMPLE["messages"][0]["content"]
    lost = T.problems(render_keeping_tools_dropping_calls, EXAMPLE)
    assert lost == ["rendering with and without the assistant's tool_calls gives the same text: the template drops tool calls"]


def test_a_template_that_keeps_tool_use_passes_and_plain_data_is_not_applicable():
    assert T.problems(render_keeping_tools, EXAMPLE) == []
    assert T.preflight(render_keeping_tools, [EXAMPLE]) == "verified"
    plain = {"messages": [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}]}
    assert T.preflight(render_dropping_tools, [plain]) == "not_applicable"  # measured nothing, and says so


def test_arrow_filled_none_fields_do_not_confuse_the_check():
    padded = json.loads(json.dumps(EXAMPLE))
    for m in padded["messages"]:
        m.setdefault("name", None)
        m.setdefault("tool_calls", None)
    padded["tools"] = json.dumps(padded["tools"])  # the form `quollity dataset` writes
    assert T.preflight(render_keeping_tools, [padded]) == "verified"


def test_data_that_would_be_truncated_is_refused_before_training():
    with pytest.raises(T.ChatTemplateError, match="would truncate"):
        T.preflight(render_keeping_tools, [EXAMPLE], count_tokens=lambda t: len(t.split()), max_length=5)
    assert T.preflight(render_keeping_tools, [EXAMPLE], count_tokens=lambda t: len(t.split()), max_length=500) == "verified"


def two_conversations(tmp_path):
    snap = W.write_snapshot(tmp_path)
    sample = tmp_path / "s.parquet"
    pq.write_table(pa.Table.from_pylist(W.sample_rows()), sample)
    out = tmp_path / "out"
    assert cli.main(["dataset", "derive", "--snapshot", str(snap), "--sample", str(sample), "--out", str(out), "--per-task", "4"]) == 0
    obs = W.write_observations(W.observe(out / "calls.jsonl", W.World()), tmp_path / "obs")
    assert cli.main(["dataset", "split", "--out", str(out), "--observations", str(obs), "--eval-fraction", "0", "--tools-dir", str(TOOLS)]) == 0
    convs = {c["frame_id"]: c for c in map(json.loads, (out / "train.jsonl").read_text().splitlines())}
    path = tmp_path / "two.jsonl"
    # one single-call and one two-call conversation: the second shows a tool result followed by another call
    path.write_text("".join(json.dumps(convs[k]) + "\n" for k in ("verify_identifier:p00", "find_abn_partial:q04")))
    return path


@slow
def test_smollm2s_template_silently_drops_tool_use_and_the_preflight_says_so(tmp_path):
    from transformers import AutoTokenizer

    tok = AutoTokenizer.from_pretrained(SMOLLM)
    ex = json.loads(two_conversations(tmp_path).read_text().splitlines()[0])
    with pytest.raises(T.ChatTemplateError, match="tool definition 'validate_abn'"):
        T.preflight(lambda m, t: tok.apply_chat_template(m, tools=t, tokenize=False), [ex])


@slow
def test_trl_trains_on_the_tool_calls_and_the_answer_not_on_the_tool_results(tmp_path):
    """Through TRL 1.17.1 itself: the tools list reaches the model's input, and with assistant_only_loss the
    labels cover exactly the calls and the final answer."""
    from datasets import load_dataset
    from transformers import AutoModelForCausalLM, AutoTokenizer
    from trl import SFTConfig, SFTTrainer

    ds = load_dataset("json", data_files=str(two_conversations(tmp_path)), split="train")
    tok = AutoTokenizer.from_pretrained(TINY_QWEN)
    model = AutoModelForCausalLM.from_pretrained(TINY_QWEN)
    args = SFTConfig(output_dir=str(tmp_path / "o"), max_steps=1, per_device_train_batch_size=1, max_length=4096, use_cpu=True,
                     report_to=[], save_strategy="no", assistant_only_loss=True)
    row = SFTTrainer(model=model, args=args, train_dataset=ds, processing_class=tok).train_dataset[1]
    seen = tok.decode(row["input_ids"])
    learned = tok.decode([t for t, lab in zip(row["input_ids"], row["labels"], strict=True) if lab != -100])
    assert '"name": "lookup_abn"' in seen and "# Tools" in seen and "<tool_response>" in seen      # tools, calls and results all rendered
    assert '"name": "search_names"' in learned and '"name": "lookup_abn"' in learned and "I found one match" in learned
    assert "<tool_response>" not in learned and '"found": true' not in learned and "# Tools" not in learned   # results and tools: not learned


@slow
def test_two_example_tool_use_fixture_run(tmp_path, monkeypatch):
    """The wiring check the plan asks for before real data: a two-step, two-example run on tool-use conversations."""
    import mlflow
    import yaml

    from quollity.train import sft

    data = two_conversations(tmp_path)
    cfg = {"experiment": "fixture-sft-tools", "run_name": "fixture-tools", "model": {"id": TINY_QWEN, "revision": "main"},
           "dataset": {"path": str(data), "allow_untracked": True},
           "lora": {"r": 4, "alpha": 8, "dropout": 0.0, "target_modules": ["q_proj", "v_proj"]},
           "training": {"max_steps": 2, "per_device_train_batch_size": 1, "learning_rate": 1.0e-4, "max_length": 4096, "seed": 0,
                        "bf16": False, "logging_steps": 1, "assistant_only_loss": True},
           "device": "cpu", "output_dir": str(tmp_path / "run")}
    (tmp_path / "tools.yaml").write_text(yaml.safe_dump(cfg))
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path / 'mlflow.db'}")
    run = mlflow.get_run(sft.run(tmp_path / "tools.yaml"))
    assert run.data.tags["quollity.chat_template.tools"] == "verified" and run.data.tags["quollity.train.assistant_only_loss"] == "true"
    assert "train_loss" in run.data.metrics

    # too short for the tools list: refused before a model is loaded, not truncated silently
    cfg["training"]["max_length"] = 512
    (tmp_path / "short.yaml").write_text(yaml.safe_dump(cfg))
    with pytest.raises(T.ChatTemplateError, match="would truncate"):
        sft.run(tmp_path / "short.yaml")


def test_qlora_is_off_unless_the_config_asks_and_then_is_nf4():
    import torch

    from quollity.train import sft

    assert sft.quantization_config({"model": {"id": "x"}}, torch.float32) is None
    q = sft.quantization_config({"model": {"id": "x", "load_in_4bit": True}}, torch.bfloat16)
    assert q.load_in_4bit and q.bnb_4bit_quant_type == "nf4" and q.bnb_4bit_compute_dtype == torch.bfloat16


@slow
def test_two_example_qlora_fixture_run(tmp_path, monkeypatch):
    """The 4-bit path end to end on CPU. Skipped where bitsandbytes is not installed (it is not a declared dependency yet)."""
    pytest.importorskip("bitsandbytes")
    import mlflow
    import yaml

    from quollity.train import sft

    cfg = {"experiment": "fixture-sft-qlora", "run_name": "fixture-qlora", "model": {"id": TINY_QWEN, "revision": "main", "load_in_4bit": True},
           "dataset": {"path": str(two_conversations(tmp_path)), "allow_untracked": True},
           "lora": {"r": 4, "alpha": 8, "dropout": 0.0, "target_modules": ["q_proj", "v_proj"]},
           "training": {"max_steps": 2, "per_device_train_batch_size": 1, "learning_rate": 1.0e-4, "max_length": 4096, "seed": 0,
                        "bf16": False, "logging_steps": 1, "assistant_only_loss": True},
           "device": "cpu", "output_dir": str(tmp_path / "run")}
    (tmp_path / "qlora.yaml").write_text(yaml.safe_dump(cfg))
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path / 'mlflow.db'}")
    run = mlflow.get_run(sft.run(tmp_path / "qlora.yaml"))
    assert run.data.tags["quollity.train.method"] == "qlora-nf4" and "train_loss" in run.data.metrics
    assert (tmp_path / "run" / "adapter" / "adapter_model.safetensors").exists()
