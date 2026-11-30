"""The test-epoch configs, templates and load paths of the three target models (decisions 36 and 37), on the real tokenizers and data.

Each model's tests are skipped where its runs/models copy or the DVC-pulled train.jsonl is absent. No weights are loaded.
(The file keeps its original name, from when Phi was the only model.)
"""

import json
from pathlib import Path

import pytest
import yaml

from quollity.train import sft
from quollity.train import tooltemplate as T

ROOT = Path(__file__).parents[1]
DATA = ROOT / "data/datasets/assemble-v1/train.jsonl"
CONFIGS = {
    "phi": ROOT / "src/quollity/train/configs/assemble-v1-phi-4-mini.yaml",
    "smollm3": ROOT / "src/quollity/train/configs/assemble-v1-smollm3-3b.yaml",
    "llama": ROOT / "src/quollity/train/configs/assemble-v1-llama-3.2-3b.yaml",
}
# What a trained assistant tool call looks like once rendered, and which transformers class must load the model.
CALL = {
    "phi": '[{"name": "lookup_abn", "parameters": {"abn": "12340036043"}}]',
    "smollm3": '<tool_call>\n{"name": "lookup_abn", "arguments": {"abn": "12340036043"}}\n</tool_call>',
    "llama": '{"name": "lookup_abn", "parameters": {"abn": "12340036043"}}',
}
CLASS = {"phi": "transformers.models.phi3.", "smollm3": "transformers.models.smollm3.", "llama": "transformers.models.llama."}
TARGETS = {
    "phi": ["qkv_proj", "o_proj", "gate_up_proj", "down_proj"],
    "smollm3": ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
    "llama": ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
}


def _cfg(key):
    return yaml.safe_load(CONFIGS[key].read_text())


def _needs(key):
    model = ROOT / _cfg(key)["model"]["id"]
    return pytest.mark.skipif(not (model / "tokenizer.json").exists() or not DATA.exists(),
                              reason=f"needs {model.relative_to(ROOT)} and data/datasets/assemble-v1 (dvc pull)")


def models(test):
    return pytest.mark.parametrize("key", [pytest.param(k, marks=_needs(k)) for k in CONFIGS])(test)


def _tok(key):
    from transformers import AutoTokenizer

    return AutoTokenizer.from_pretrained(ROOT / _cfg(key)["model"]["id"])


@pytest.mark.parametrize("key", list(CONFIGS))
def test_config_pins_the_release_and_targets_the_models_own_layers(key):
    cfg = _cfg(key)
    assert cfg["model"]["load_in_4bit"] is True and cfg["training"]["gradient_checkpointing"] is True
    assert len(cfg["model"]["hub"]["commit"]) == 40 and set(cfg["model"]["weights_sha256"]) == {
        "model-00001-of-00002.safetensors", "model-00002-of-00002.safetensors"}
    assert all(len(h) == 64 for h in cfg["model"]["weights_sha256"].values())
    assert cfg["lora"]["target_modules"] == TARGETS[key]
    assert (ROOT / cfg["model"]["chat_template"]).is_file()


@models
def test_every_lora_target_is_a_layer_of_the_model(key):
    names = json.loads((ROOT / _cfg(key)["model"]["id"] / "model.safetensors.index.json").read_text())["weight_map"]
    for target in _cfg(key)["lora"]["target_modules"]:
        assert any(f".{target}." in n for n in names), target


@models
def test_the_template_keeps_every_tool_use_row_and_fits_max_length(key):
    cfg, tok = _cfg(key), _tok(key)
    tok.chat_template = (ROOT / cfg["model"]["chat_template"]).read_text()
    rows = [json.loads(line) for line in DATA.open()]
    render = lambda m, t: tok.apply_chat_template(m, tools=t, tokenize=False)
    status = T.preflight(render, rows, count_tokens=lambda s: len(tok(s, add_special_tokens=False)["input_ids"]),
                         max_length=cfg["training"]["max_length"])
    assert status == "verified"


@models
def test_the_template_renders_inspects_tool_call_shape_like_the_training_shape(key):
    """The eval (Inspect hf/) passes {function: name, arguments} and flat tools; training passes {function: {name, arguments}} and {type, function} tools."""
    tok, tpl = _tok(key), (ROOT / _cfg(key)["model"]["chat_template"]).read_text()
    user = {"role": "user", "content": "Check ABN 12340036043"}
    openai = {"role": "assistant", "content": "", "tool_calls": [{"type": "function", "function": {"name": "lookup_abn", "arguments": {"abn": "12340036043"}}}]}
    inspect = {"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "function": "lookup_abn", "arguments": {"abn": "12340036043"}, "type": "function"}]}
    a, b = (tok.apply_chat_template([user, m], tokenize=False, chat_template=tpl) for m in (openai, inspect))
    assert a == b and CALL[key] in a
    schema = {"type": "object", "properties": {"abn": {"type": "string", "description": "An ABN."}}, "required": ["abn"]}
    flat = [{"name": "lookup_abn", "description": "Look up an ABN.", "parameters": schema}]
    wrapped = [{"type": "function", "function": f} for f in flat]
    render = lambda tools: tok.apply_chat_template([user], tools=tools, tokenize=False, chat_template=tpl)
    assert render(flat) == render(wrapped), "the model must see the same tool list in eval as in training"


@models
def test_a_trained_call_is_read_back_by_inspects_parser(key):
    """The text the template trains the model to emit must come back as the same call through HFHandler."""
    from inspect_ai.model._providers.util import HFHandler
    from inspect_ai.tool import ToolInfo, ToolParams

    tools = [ToolInfo(name="lookup_abn", description="Look up an ABN.",
                      parameters=ToolParams.model_validate({"type": "object", "properties": {"abn": {"type": "string"}}, "required": ["abn"]}))]
    got = HFHandler(f"runs/models/{key}").parse_assistant_response(CALL[key], tools).tool_calls
    assert got and got[0].function == "lookup_abn" and got[0].arguments == {"abn": "12340036043"} and not got[0].parse_error


@models
def test_the_model_loads_as_the_builtin_class_and_the_trainer_never_asks_for_remote_code(key, monkeypatch):
    """Some folders ship their own modeling code. Loading it would run code from the download; the built-in class must be used."""
    from transformers import AutoConfig, AutoModelForCausalLM
    from transformers.models.auto.modeling_auto import MODEL_FOR_CAUSAL_LM_MAPPING

    conf = AutoConfig.from_pretrained(ROOT / _cfg(key)["model"]["id"])
    assert MODEL_FOR_CAUSAL_LM_MAPPING[type(conf)].__module__.startswith(CLASS[key])

    seen = {}

    class Stop(Exception):
        pass

    def capture(*args, **kwargs):
        seen.update(kwargs)
        raise Stop

    monkeypatch.setattr(AutoModelForCausalLM, "from_pretrained", capture)
    monkeypatch.setattr(sft, "weights_identity", lambda *a, **k: {})  # hashing 7 GB is not what this test is about
    monkeypatch.setenv("MLFLOW_TRACKING_URI", "sqlite:///:memory:")
    monkeypatch.chdir(ROOT)
    with pytest.raises(Stop):
        sft.run(CONFIGS[key])
    assert not seen.get("trust_remote_code") and seen["use_safetensors"] is True
    assert seen["quantization_config"].load_in_4bit


def test_the_rendered_date_does_not_follow_the_clock():
    """strftime_now in a template makes the same row render differently on different days (SmolLM3 and Llama stock do)."""
    for t in (ROOT / "src/quollity/train/templates").glob("*.jinja"):
        assert "strftime_now(" not in t.read_text(), t.name


def test_a_local_copy_whose_weights_differ_from_the_pin_is_refused(tmp_path):
    (tmp_path / "model.safetensors").write_bytes(b"not the release")
    assert set(sft.weights_identity(str(tmp_path))) == {"model.safetensors"}
    with pytest.raises(ValueError, match="do not match"):
        sft.weights_identity(str(tmp_path), {"model.safetensors": "0" * 64})
