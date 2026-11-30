"""The cloud job backend (decision 61). SkyPilot is faked at the bridge, except in the one test that
asks the real SkyPilot (installed by `make setup-cloud`) to read a task we built. Nothing is launched."""

import json
import time

import pytest

from quollity import jobs
from quollity.jobs import cloud, local


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv(local.DIR_ENV, str(tmp_path / "jobs"))
    monkeypatch.setenv("MLFLOW_TRACKING_URI", "https://quollity.example.org:8443")
    conns = tmp_path / "connections.yaml"
    conns.write_text("team-s3:\n  url: s3://bucket/dvc\n  env: [AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY]\n")
    monkeypatch.setenv("QUOLLITY_CONNECTIONS", str(conns))
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "made-up-id")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "made-up-secret")  # pragma: allowlist secret -- made-up test value
    for k in cloud.CLOUD_SECRETS:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(cloud, "_dvc_remote", lambda: ("team-s3", "s3://bucket/dvc"))
    return tmp_path


class FakeSky:
    """Stands in for the bridge: records launches, answers the queue from what it was told."""

    def __init__(self):
        self.launched, self.cancelled, self.records = [], [], {}

    def __call__(self, req):
        if req["op"] == "launch":
            self.launched.append(req["task"])
            self.records[req["task"]["name"]] = {"name": req["task"]["name"], "status": "PENDING", "sky_id": 7}
            return {"sky_id": 7}
        if req["op"] == "queue":
            return {"jobs": list(self.records.values())}
        if req["op"] == "cancel":
            self.cancelled.append(req["name"])
            return {"ok": True}
        if req["op"] == "logs":
            return {"log": f"log of {req['name']}\n"}
        raise AssertionError(req)


@pytest.fixture
def sky(env, monkeypatch):
    fake = FakeSky()
    monkeypatch.setattr(cloud, "_bridge", fake)
    return fake


def spec(*args, **res):
    return jobs.JobSpec("train", args or ("--config", "c.yaml"), jobs.Resources(**res), submitted_by="ana")


def test_a_gpu_job_is_set_up_from_the_lock_with_cuda_torch_and_its_data(env):
    t = cloud.task(spec("--config", "my config.yaml", accelerators="A100:1", infra="runpod", use_spot=True,
                        memory="32g", cpus=8), "j-abc")
    assert "uv sync --frozen --extra train --extra eval --extra s3" in t["setup"]
    assert f"--index-url {cloud.TORCH_CUDA_INDEX}" in t["setup"]
    assert t["setup"].index("uv sync") < t["setup"].index("--index-url") < t["setup"].index("dvc pull")
    assert t["run"].endswith("uv run --no-sync quollity train --config 'my config.yaml'")
    assert t["resources"] == {"cpus": 8, "memory": 32.0, "accelerators": "A100:1", "infra": "runpod", "use_spot": True}
    assert t["envs"] == {"QUOLLITY_JOB_ID": "j-abc", "QUOLLITY_JOB_SUBMITTED_BY": "ana",
                         "MLFLOW_TRACKING_URI": "https://quollity.example.org:8443"}


def test_a_cpu_job_keeps_the_locked_torch(env):
    assert "--index-url" not in cloud.task(spec(), "j-abc")["setup"]


def test_credentials_go_as_secrets_and_only_their_names_are_kept(env, sky, monkeypatch):
    monkeypatch.setenv("QUOLLITY_JOB_CLIENT_SECRET", "made-up-client-secret")  # pragma: allowlist secret -- made-up test value
    job = cloud.CloudBackend().submit(spec())
    [t] = sky.launched
    assert t["secrets"] == {"AWS_ACCESS_KEY_ID": "made-up-id", "AWS_SECRET_ACCESS_KEY": "made-up-secret",  # pragma: allowlist secret -- made-up test values
                            "QUOLLITY_JOB_CLIENT_SECRET": "made-up-client-secret"}  # pragma: allowlist secret -- made-up test value
    assert "made-up" not in t["setup"] + t["run"] + json.dumps(t["envs"])
    saved = (env / "jobs" / "cloud" / job.id / "job.json").read_text()
    assert "made-up" not in saved
    assert json.loads(saved)["secrets"] == ["AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "QUOLLITY_JOB_CLIENT_SECRET"]


@pytest.mark.parametrize("setup,match", [
    (lambda mp: mp.setenv("MLFLOW_TRACKING_URI", "sqlite:///mlflow.db"), "an MLflow server it can reach"),
    (lambda mp: mp.delenv("MLFLOW_TRACKING_URI"), "unset, so the local SQLite file"),
    (lambda mp: mp.setattr(cloud, "_dvc_remote", lambda: ("local", "/home/me/.dvcstore")), "a folder on this machine"),
    (lambda mp: mp.delenv("AWS_SECRET_ACCESS_KEY"), "needs AWS_SECRET_ACCESS_KEY set here"),
])
def test_what_a_cloud_machine_could_not_do_is_refused_before_launch(env, sky, monkeypatch, setup, match):
    setup(monkeypatch)
    with pytest.raises(jobs.JobError, match=match):
        cloud.CloudBackend().submit(spec())
    assert not sky.launched and not (env / "jobs" / "cloud").exists()


@pytest.mark.parametrize("status,state", [
    ("PENDING", "queued"), ("STARTING", "queued"), ("RUNNING", "running"), ("RECOVERING", "running"),
    ("SUCCEEDED", "succeeded"), ("CANCELLED", "cancelled"), ("FAILED_SETUP", "failed"), ("FAILED_NO_RESOURCE", "failed"),
])
def test_skypilot_states_map_onto_ours(sky, status, state):
    b = cloud.CloudBackend()
    job = b.submit(spec())
    sky.records[job.id].update(status=status, failure_reason="no A100 anywhere" if "FAILED" in status else None,
                               start_at=1764460800.0)
    got = b.get(job.id)
    assert got.state == state and got.started == "2025-11-30T00:00:00+00:00"
    if status == "RECOVERING":
        assert "restarting on another" in got.detail
    if status == "FAILED_NO_RESOURCE":
        assert got.detail == "no A100 anywhere"


def test_a_launch_skypilot_refused_is_kept_as_failed(sky, monkeypatch):
    def refuse(req):
        if req["op"] == "launch":
            raise jobs.JobError("SkyPilot: no cloud is enabled")
        return sky(req)

    monkeypatch.setattr(cloud, "_bridge", refuse)
    b = cloud.CloudBackend()
    with pytest.raises(jobs.JobError, match="no cloud is enabled"):
        b.submit(spec())
    [job] = b.list()
    assert job.state == "failed" and "no cloud is enabled" in job.detail


def test_cancel_logs_and_finding_a_job_by_id(sky, env):
    b = cloud.CloudBackend()
    job = b.submit(spec())
    assert jobs.locate(job.id).name == "cloud"
    assert b.logs(job.id) == f"log of {job.id}\n"
    b.cancel(job.id)
    assert sky.cancelled == [job.id]
    sky.records[job.id]["status"] = "SUCCEEDED"
    with pytest.raises(jobs.JobError, match="already succeeded"):
        b.cancel(job.id)
    assert [j.id for j in jobs.all_jobs()] == [job.id]
    with pytest.raises(jobs.JobError, match="no job"):
        jobs.locate("j-nothere")


def test_the_local_backend_refuses_cloud_resources(env):
    with pytest.raises(jobs.JobError, match="resources apply to the cloud backend"):
        local.LocalBackend().submit(spec(accelerators="A100:1"))


def test_without_skypilot_installed_it_says_how_to_install_it(env, monkeypatch, tmp_path):
    monkeypatch.setenv(cloud.SKY_PYTHON_ENV, str(tmp_path / "no-such-python"))
    with pytest.raises(jobs.JobError, match="make setup-cloud"):
        cloud.CloudBackend().submit(spec())


@pytest.mark.skipif(not cloud.sky_python().is_file(), reason="SkyPilot not installed here (make setup-cloud)")
def test_the_real_skypilot_reads_our_task_as_meant(env):
    t = cloud.task(spec(accelerators="A100:1", infra="runpod", use_spot=True, memory="32g"), "j-abc")
    got = cloud._bridge({"op": "validate", "task": t})["task"]
    assert got["name"] == "j-abc" and got["run"] == t["run"] and got["setup"] == t["setup"]
    assert got["resources"]["accelerators"] == {"A100": 1}
    assert (got["resources"]["infra"], got["resources"]["use_spot"]) == ("runpod", True)
    assert got["envs"] == t["envs"] and "secrets" not in got


# A cloud job's sign-in to the team server: client credentials, refreshed before they expire.

@pytest.fixture
def idp(monkeypatch):
    """A stand-in OpenID provider on loopback that hands out numbered tokens."""
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from urllib.parse import parse_qs

    from quollity.jobs import signin as T

    issued = []

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _json(self, doc):
            body = json.dumps(doc).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            self._json({"token_endpoint": f"http://127.0.0.1:{srv.server_port}/token"})

        def do_POST(self):
            form = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
            issued.append(form)
            self._json({"access_token": f"tok-{len(issued)}", "expires_in": 300})

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv(T.ISSUER_ENV, f"http://127.0.0.1:{srv.server_port}/realms/quollity")
    monkeypatch.setenv(T.CLIENT_ID_ENV, "quollity-jobs")
    monkeypatch.setenv(T.CLIENT_SECRET_ENV, "made-up")  # pragma: allowlist secret -- made-up test value
    monkeypatch.setattr(T, "_cached", {})
    yield issued
    srv.shutdown()


def test_a_job_signs_in_with_client_credentials_and_refreshes_before_expiry(idp, monkeypatch):
    from mlflow.tracking.request_header.registry import resolve_request_headers

    from quollity.jobs import signin as T

    monkeypatch.delenv(jobs.JOB_ENV, raising=False)
    assert "Authorization" not in resolve_request_headers(), "outside a job nothing signs in"
    monkeypatch.setenv(jobs.JOB_ENV, "j-abc")
    assert resolve_request_headers()["Authorization"] == "Bearer tok-1"
    assert idp[0] == {"grant_type": ["client_credentials"], "client_id": ["quollity-jobs"], "client_secret": ["made-up"]}
    t0 = time.time()
    assert T.access_token(now=t0 + 200) == "tok-1", "still valid: no new request"
    assert T.access_token(now=t0 + 250) == "tok-2", "within a minute of expiry: fetched again"
    assert len(idp) == 2


def test_the_surface_submits_to_the_cloud_and_says_why_when_it_cannot(sky, env, monkeypatch):
    from fastapi.testclient import TestClient

    from quollity.surface.api import create_app

    client = TestClient(create_app(evalsets_dir=env / "evalsets"))
    body = {"kind": "train", "args": "--config c.yaml", "backend": "cloud", "gpus": "A100:1", "infra": "runpod", "spot": True}
    r = client.post("/api/jobs", json=body)
    assert r.status_code == 201, r.text
    assert r.json()["backend"] == "cloud"
    assert sky.launched[0]["resources"] == {"accelerators": "A100:1", "infra": "runpod", "use_spot": True}
    assert client.post(f"/api/jobs/{r.json()['id']}/cancel").status_code == 200
    assert sky.cancelled == [r.json()["id"]]

    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{env / 'mlflow.db'}")
    r = TestClient(create_app(evalsets_dir=env / "evalsets")).post("/api/jobs", json=body)
    assert r.status_code == 400 and "an MLflow server it can reach" in r.json()["detail"]
