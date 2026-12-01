"""`quollity notebook` (decision 66): the image tag and the container's layout.

The last test runs the real image and is opt-in, like the other slow tests: it needs podman and the
built image (`quollity notebook build`, several minutes the first time).
"""

import os
import subprocess

import pytest

from quollity import notebook as N
from quollity.provenance import repo_root


def _repo(tmp_path):
    for rel in N._HASHED:
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"{rel}\n")
    (tmp_path / "packages").mkdir()
    (tmp_path / "packages" / "x.py").write_text("x = 1\n")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "add", "."], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"],
                   check=True)
    return tmp_path


def test_tag_follows_the_lock_and_vendored_code_not_src(tmp_path):
    root = _repo(tmp_path)
    first = N.image_tag(root)
    assert first == N.image_tag(root) and first.startswith(N.IMAGE + ":")
    (root / "src").mkdir()
    (root / "src" / "y.py").write_text("y = 1\n")
    assert N.image_tag(root) == first  # our code is mounted, not baked in
    (root / "packages" / "x.py").write_text("x = 2\n")
    edited = N.image_tag(root)
    assert edited != first  # an uncommitted change to vendored code needs a rebuild
    (root / "uv.lock").write_text("changed\n")
    assert N.image_tag(root) not in (first, edited)


def _flags(cmd, flag):
    return [cmd[i + 1] for i, a in enumerate(cmd) if a == flag]


def test_layout_matches_the_team_hub(tmp_path, monkeypatch):
    monkeypatch.delenv("MLFLOW_TRACKING_URI", raising=False)
    monkeypatch.setenv("HF_HOME", str(tmp_path / "hf"))
    cmd = N.run_command(tmp_path, "img:1", 8890)
    root = str(tmp_path.resolve())
    vols = _flags(cmd, "-v")
    assert f"{root}:{root}" in vols  # same path: the record's artifact paths stay valid
    assert f"{root}/data:/quollity/input:ro" in vols
    assert f"{tmp_path / 'hf'}:/root/.cache/huggingface" in vols
    env = _flags(cmd, "-e")
    assert f"PYTHONPATH={root}/src" in env and f"MLFLOW_TRACKING_URI=sqlite:///{root}/mlflow.db" in env
    assert f"_MLFLOW_SERVER_ARTIFACT_ROOT={root}/mlruns" in env  # not notebooks/mlruns
    assert "--ip=127.0.0.1" in cmd and "--port=8890" in cmd and not any("0.0.0.0" in a for a in cmd)
    assert f"--ServerApp.root_dir={root}/notebooks" in cmd and "label=disable" in cmd


def test_a_tracking_server_is_kept(tmp_path, monkeypatch):
    monkeypatch.setenv("MLFLOW_TRACKING_URI", "http://127.0.0.1:4180")
    env = _flags(N.run_command(tmp_path, "img:1", 8888), "-e")
    assert "MLFLOW_TRACKING_URI=http://127.0.0.1:4180" in env
    # It would make the client apply the server's artifact host policy to the server's own URIs.
    assert not any(e.startswith("_MLFLOW_SERVER_ARTIFACT_ROOT=") for e in env)


def test_outside_the_repository_says_so(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(N.NotebookError, match="not inside the repository"):
        N._root()


@pytest.mark.skipif(os.environ.get("QUOLLITY_RUN_SLOW") != "1", reason="set QUOLLITY_RUN_SLOW=1; needs podman and the built image")
def test_the_image_sees_the_project_as_the_host_does():
    root = repo_root()
    tag = N.image_tag(root)
    if not N.image_exists(tag):
        pytest.skip(f"{tag} not built; run `quollity notebook build`")
    probe = (
        "import os, quollity, quollity.tracking as t, jupyterlab;"
        "print(quollity.__file__); print(t.configure());"
        "print(os.access('/quollity/input', os.W_OK)); print(jupyterlab.__version__);"
        # Where a new experiment's files would go, read without creating one: from notebooks/,
        # MLflow's own default would be notebooks/mlruns.
        "from mlflow.tracking._tracking_service.utils import _get_store; print(_get_store().artifact_root_uri)"
    )
    cmd = N.run_command(root, tag, 8888)
    cmd = cmd[: cmd.index(tag) + 1] + ["python", "-c", probe]
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=300, cwd=root)
    assert out.returncode == 0, out.stderr
    lines = out.stdout.strip().splitlines()[-5:]
    assert lines[0] == str(root / "src" / "quollity" / "__init__.py")  # the mounted code, not the image's copy
    assert lines[1] == N.tracking_uri(root) and lines[2] == "False" and lines[3] == "4.6.6"
    assert lines[4].removeprefix("file://") == str(root / "mlruns")
