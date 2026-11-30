from pathlib import Path

from quollity import provenance


def test_capture_records_upstream_and_packages():
    ec = provenance.capture()
    tags = ec.to_tags()
    assert tags["quollity.env.python"] == ec.python
    assert len(tags["quollity.env.upstream.mlflow"]) == 40
    assert tags["quollity.env.pkg.mlflow"] == ec.packages["mlflow"]


def test_resource_meter_always_states_whether_energy_was_measured():
    with provenance.ResourceMeter() as m:
        sum(range(10_000))
    metrics, tags = m.metrics(), m.tags()
    assert metrics["resource.wall_seconds"] >= 0
    assert metrics["resource.peak_rss_bytes"] > 0
    assert tags["quollity.energy_measured"] in {"true", "false"}
    assert ("resource.energy_joules" in metrics) == (tags["quollity.energy_measured"] == "true")


def test_file_sha256_missing_is_none(tmp_path: Path):
    assert provenance.file_sha256(tmp_path / "nope") is None
