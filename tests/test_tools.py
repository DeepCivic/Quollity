from pathlib import Path

from quollity.eval import tools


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
    # a git pin records the full commit, a release pin its sha256: either way the record names exactly what ran
    assert env.server == spec.name and env.tools == ["lei_lookup"] and len(env.launch["pin"]["commit"]) == 40


def test_container_launch_is_one_podman_run_per_session(monkeypatch):
    monkeypatch.setenv("QUOLLITY_PODMAN", "podman")
    spec = tools.load_spec("privacy")
    cmd = [spec.resolved_command(), *spec.resolved_args()]
    assert cmd[:4] == ["podman", "run", "-i", "--rm"] and cmd[cmd.index("--network") + 1] == "none"
    assert any(a.endswith(":/work:ro") for a in cmd) and cmd[-2:] == [spec.image, "serve"]
    abr = tools.load_spec("abr")
    args = abr.resolved_args()
    assert "--network" not in args and "abr_guid,type=env,target=ABR_GUID" in args
    assert "ABR_ALLOW_INDEX_BUILD=0" in args and abr.resolved_env() == {}


def test_image_tag_changes_with_the_build_recipe():
    spec = tools.load_spec("ausecon")
    before = spec.image
    spec.container = {**spec.container, "base": "example.org/base@sha256:" + "0" * 64}
    assert spec.image != before and spec.image.startswith("localhost/quollity-mcp-ausecon:0b2d925b127a-")


def test_launch_record_names_secrets_but_never_holds_them(monkeypatch):
    monkeypatch.setenv("QUOLLITY_PODMAN", "false")  # image lookup fails, so image_id is None
    rec = tools.load_spec("abr").launch_record()
    assert rec["secrets"] == ["ABR_GUID"] and "secrets" not in rec["container"] and rec["image_id"] is None
