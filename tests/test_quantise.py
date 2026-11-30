"""Quantisation wiring without the binaries: the pin, safe extraction, the lineage record."""

import io
import os
import tarfile
from pathlib import Path

import mlflow
import pytest

from quollity.quant import llamacpp, quantise, serve

SMOKE_MODEL = "HuggingFaceTB/SmolLM2-135M-Instruct"  # pragma: allowlist secret -- a public HF model id


def test_spec_pins_are_exact():
    spec = llamacpp.load_spec()
    assert len(spec.commit) == 40 and len(spec.pin["asset"]["sha256"]) == 64
    assert spec.tag in spec.pin["asset"]["url"] and spec.pin["asset"]["binaries"] == ["llama-server", "llama-quantize"]
    assert spec.record()["commit"] == spec.commit


def _tar(tmp_path: Path, members: dict[str, bytes], exe: set[str] = frozenset()) -> Path:
    archive = tmp_path / "build.tar.gz"
    with tarfile.open(archive, "w:gz") as t:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o755 if name in exe else 0o644
            t.addfile(info, io.BytesIO(data))
    return archive


def test_extract_flat_drops_top_dir_and_keeps_exec_bits(tmp_path: Path):
    archive = _tar(tmp_path, {"llama-b1/llama-server": b"#!bin", "llama-b1/libllama.so": b"so"}, exe={"llama-b1/llama-server"})
    out = llamacpp.extract_flat(archive, tmp_path / "bin")
    assert sorted(p.name for p in out) == ["libllama.so", "llama-server"]
    assert os.access(tmp_path / "bin" / "llama-server", os.X_OK) and not os.access(tmp_path / "bin" / "libllama.so", os.X_OK)


def test_extract_flat_keeps_soname_links_and_refuses_others(tmp_path: Path):
    archive = tmp_path / "links.tar.gz"
    with tarfile.open(archive, "w:gz") as t:
        data = b"so"
        info = tarfile.TarInfo("llama-b1/libllama.so.0.8.0")
        info.size = len(data)
        t.addfile(info, io.BytesIO(data))
        link = tarfile.TarInfo("llama-b1/libllama.so.0")
        link.type, link.linkname = tarfile.SYMTYPE, "libllama.so.0.8.0"
        t.addfile(link)
    llamacpp.extract_flat(archive, tmp_path / "bin")
    assert (tmp_path / "bin" / "libllama.so.0").read_bytes() == b"so"
    llamacpp.extract_flat(archive, tmp_path / "bin")  # re-extraction over an existing link

    bad = tmp_path / "bad.tar.gz"
    with tarfile.open(bad, "w:gz") as t:
        link = tarfile.TarInfo("llama-b1/libllama.so.0")
        link.type, link.linkname = tarfile.SYMTYPE, "../../etc/passwd"
        t.addfile(link)
    with pytest.raises(RuntimeError):
        llamacpp.extract_flat(bad, tmp_path / "bin2")


def test_extract_flat_refuses_escapes(tmp_path: Path):
    archive = _tar(tmp_path, {"llama-b1/../evil": b"x"})
    with pytest.raises(RuntimeError):
        llamacpp.extract_flat(archive, tmp_path / "bin")


def test_quantised_model_has_lineage_and_digest(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path / 'mlflow.db'}")
    from quollity import tracking

    tracking.configure()
    mlflow.set_experiment("fixture-quant")
    gguf = tmp_path / "model-Q8_0.gguf"
    gguf.write_bytes(b"GGUF" + b"\0" * 100)
    with mlflow.start_run():
        parent = mlflow.create_external_model(name="base-fixture", tags={"quollity.lineage.kind": "base", "quollity.hf.id": "org/fixture"})
        mid = quantise.log_quantised_model(gguf=gguf, method="Q8_0", parent=parent.model_id, source_dir=tmp_path, build={"runtime": "llama.cpp", "tag": "bTEST", "commit": "c" * 40})
    lm = mlflow.get_logged_model(mid)
    t = lm.tags
    assert t["quollity.lineage.kind"] == "quantised" and t["quollity.lineage.parent"] == parent.model_id
    assert t["quollity.quant.method"] == "Q8_0" and t["quollity.hf.id"] == "org/fixture" and len(t["quollity.gguf.sha256"]) == 64
    names = [a.path for a in mlflow.MlflowClient().list_logged_model_artifacts(mid)]
    assert names == ["model-Q8_0.gguf"]
    # serve resolves the local file by its recorded digest without downloading
    path, _ = serve.resolve_gguf(None, mid)
    assert path == gguf


def test_server_command_turns_tool_calling_on():
    spec = llamacpp.load_spec()
    cmd = llamacpp.server_command(spec, Path("m.gguf"), port=9000, alias="x", threads=4)
    assert "--jinja" in cmd and "--alias" in cmd and cmd[cmd.index("--port") + 1] == "9000" and cmd[cmd.index("--threads") + 1] == "4"
    assert serve.env_lines(9000) == ["export LLAMACPP_BASE_URL=http://127.0.0.1:9000/v1", "export LLAMACPP_API_KEY=none"]  # pragma: allowlist secret -- the key is literally "none"; llama-server has no auth


def test_converter_view_rewrites_v5_tokenizer_config_only(tmp_path: Path):
    """transformers 5 writes extra_special_tokens as a list; the converter's 4.x needs it moved."""
    import json

    hf = tmp_path / "SmolModel"
    hf.mkdir()
    (hf / "model.safetensors").write_bytes(b"weights")
    original = {"extra_special_tokens": ["<|im_start|>", "<|im_end|>"], "additional_special_tokens": ["<|im_end|>"], "eos_token": "<|im_end|>"}
    (hf / "tokenizer_config.json").write_text(json.dumps(original))
    stage = llamacpp.stage_for_converter(hf, tmp_path / "stage")
    assert stage.name == "SmolModel" and (stage / "model.safetensors").is_symlink()
    staged = json.loads((stage / "tokenizer_config.json").read_text())
    assert "extra_special_tokens" not in staged and staged["additional_special_tokens"] == ["<|im_end|>", "<|im_start|>"]
    assert staged["eos_token"] == "<|im_end|>"
    assert json.loads((hf / "tokenizer_config.json").read_text()) == original  # the model directory is untouched
    # a 4.x-style dict is left as it is
    (hf / "tokenizer_config.json").write_text(json.dumps({"extra_special_tokens": {"image_token": "<img>"}}))
    again = llamacpp.stage_for_converter(hf, tmp_path / "stage2")
    assert (again / "tokenizer_config.json").is_symlink()


@pytest.mark.skipif(os.environ.get("QUOLLITY_RUN_SLOW") != "1", reason="set QUOLLITY_RUN_SLOW=1; downloads llama.cpp and a 135M model")
def test_quantise_end_to_end(tmp_path: Path, monkeypatch):
    """Fetch the pinned build, convert and quantise SmolLM2-135M-Instruct, check the record."""
    from transformers import AutoModelForCausalLM, AutoTokenizer

    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path / 'mlflow.db'}")
    hf_dir = tmp_path / "hf"
    AutoModelForCausalLM.from_pretrained(SMOKE_MODEL, use_safetensors=True).save_pretrained(hf_dir, safe_serialization=True)
    AutoTokenizer.from_pretrained(SMOKE_MODEL).save_pretrained(hf_dir)
    mid = quantise.quantise(model_path=str(hf_dir), method="Q8_0", out=str(tmp_path / "q"), experiment="fixture-quant", upload=False)
    lm = mlflow.get_logged_model(mid)
    assert lm.tags["quollity.lineage.kind"] == "quantised" and (tmp_path / "q" / "model-Q8_0.gguf").stat().st_size > 1e6
