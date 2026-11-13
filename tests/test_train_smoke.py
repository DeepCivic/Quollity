"""End-to-end wiring check for `mlops train`. Opt-in: downloads a 135M model and trains 2 steps."""

import os

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("MLOPS_RUN_SLOW") != "1", reason="set MLOPS_RUN_SLOW=1; needs network and ~1 min"
)


def test_sft_smoke_leaves_a_complete_record(tmp_path, monkeypatch):
    import mlflow

    from mlops.train import sft

    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path / 'mlflow.db'}")
    run_id = sft.run("tests/fixtures/sft/smoke.yaml")
    run = mlflow.get_run(run_id)
    t = run.data.tags
    assert t["mlops.dataset.tracking"] == "none" and t["mlops.dataset.hash"].startswith("sha256:")
    assert t["mlops.energy_measured"] in {"true", "false"}
    assert len(t["mlops.env.code.commit"]) == 40
    assert "resource.wall_seconds" in run.data.metrics and "train_loss" in run.data.metrics
    adapter = mlflow.get_logged_model(t["mlops.model_id"])
    base = mlflow.get_logged_model(t["mlops.base_model_id"])
    assert adapter.tags[sft.LINEAGE_KIND] == "finetuned" and adapter.tags[sft.LINEAGE_PARENT] == base.model_id
    assert base.tags[sft.LINEAGE_KIND] == "base"
    names = [a.path for a in mlflow.MlflowClient().list_logged_model_artifacts(adapter.model_id)]
    assert "adapter_model.safetensors" in names and not any(n.endswith(".bin") for n in names)
