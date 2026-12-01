"""End-to-end wiring check for `quollity train`. Opt-in: downloads a 135M model and trains 2 steps."""

import os

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("QUOLLITY_RUN_SLOW") != "1", reason="set QUOLLITY_RUN_SLOW=1; needs network and ~1 min"
)


def test_sft_smoke_leaves_a_complete_record(tmp_path, monkeypatch):
    import mlflow

    from quollity.train import sft

    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path / 'mlflow.db'}")
    # The override path a cloud GPU job uses (`--device cuda`), exercised with the device this host has.
    run_id = sft.run("tests/fixtures/sft/smoke.yaml", device="cpu")
    run = mlflow.get_run(run_id)
    t = run.data.tags
    assert t["quollity.train.device_override"] == "cpu" and run.data.params["cfg.device"] == "cpu"
    assert t["quollity.dataset.tracking"] == "none" and t["quollity.dataset.hash"].startswith("sha256:")
    assert t["quollity.energy_measured"] in {"true", "false"}
    assert len(t["quollity.env.code.commit"]) == 40
    assert "resource.wall_seconds" in run.data.metrics and "train_loss" in run.data.metrics
    adapter = mlflow.get_logged_model(t["quollity.model_id"])
    base = mlflow.get_logged_model(t["quollity.base_model_id"])
    assert adapter.tags[sft.LINEAGE_KIND] == "finetuned" and adapter.tags[sft.LINEAGE_PARENT] == base.model_id
    assert base.tags[sft.LINEAGE_KIND] == "base"
    names = [a.path for a in mlflow.MlflowClient().list_logged_model_artifacts(adapter.model_id)]
    assert "adapter_model.safetensors" in names and not any(n.endswith(".bin") for n in names)
