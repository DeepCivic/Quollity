from pathlib import Path

from mlops.eval import tools


def test_specs_load_and_name_rule():
    for key in tools.all_keys():
        spec = tools.load_spec(key)
        ns, slug = spec.name.split("/")
        assert ns and slug and spec.pin["kind"] in {"release-asset", "git"}


def test_schema_digest_is_order_independent():
    a = [{"name": "x", "input_schema": {"type": "object"}}, {"name": "y", "description": "d"}]
    assert tools.schema_digest(a) == tools.schema_digest(list(reversed(a)))
    assert tools.schema_digest(a) != tools.schema_digest(a[:1])


def test_lock_constraints_pin_every_package(tmp_path: Path):
    lock = tmp_path / "uv.lock"
    lock.write_text('[[package]]\nname = "a"\nversion = "1.0"\n\n[[package]]\nname = "b"\nversion = "2.1"\n')
    assert tools._lock_constraints(lock) == ["a==1.0", "b==2.1"]


def test_environment_record_matches_contract():
    spec = tools.load_spec("gleif")
    env = tools.environment(spec, [{"name": "lei_lookup"}])
    assert env.server == spec.name and env.tools == ["lei_lookup"] and env.launch["pin"]["sha256"]
