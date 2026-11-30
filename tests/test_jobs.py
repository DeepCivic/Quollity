"""Jobs and the local backend (decision 60), with real supervisor processes in a scratch spool.

The commands are swapped for short Python snippets through `local.argv`, so the tests exercise
the real queueing, signalling and recording without running a training job.
"""

import json
import sys
import time

import pytest

from mlops import cli, jobs
from mlops.jobs import local
from mlops.jobs.context import JobContext


@pytest.fixture
def backend(tmp_path, monkeypatch):
    monkeypatch.setenv(local.DIR_ENV, str(tmp_path / "jobs"))
    return local.LocalBackend()


def runs(monkeypatch, code: str):
    """Make the next submitted job run *code* instead of an mlops command."""
    monkeypatch.setattr(local, "argv", lambda spec: [sys.executable, "-c", code])


def wait(b, job_id, *states, timeout=30):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        job = b.get(job_id)
        if job.state in states:
            return job
        time.sleep(0.1)
    raise AssertionError(f"{job_id} still {b.get(job_id).state}, wanted {states}")


def submit(b, kind="train", *args):
    return b.submit(jobs.JobSpec(kind, args, submitted_by="ana"))


def test_a_job_that_exits_0_succeeds_and_keeps_its_output(backend, monkeypatch):
    runs(monkeypatch, "print('step 1'); print('step 2')")
    job = submit(backend)
    done = wait(backend, job.id, "succeeded", "failed")
    assert (done.state, done.exit_code, done.submitted_by) == ("succeeded", 0, "ana")
    assert done.started and done.finished
    assert backend.logs(job.id) == "step 1\nstep 2\n"
    assert backend.logs(job.id, tail=1) == "step 2\n"


def test_a_job_that_exits_non_zero_fails_and_says_why(backend, monkeypatch):
    runs(monkeypatch, "import sys; print('bad config', file=sys.stderr); sys.exit(3)")
    done = wait(backend, submit(backend).id, "succeeded", "failed")
    assert (done.state, done.exit_code) == ("failed", 3)
    assert "exited with 3" in done.detail and "bad config" in backend.logs(done.id)


def test_jobs_take_turns_and_cancelling_the_first_lets_the_next_run(backend, monkeypatch):
    runs(monkeypatch, "import time; print('started', flush=True); time.sleep(60)")
    first = submit(backend)
    wait(backend, first.id, "running")
    runs(monkeypatch, "print('second')")
    second = submit(backend)
    time.sleep(1)
    assert backend.get(second.id).state == "queued", "one job at a time on this machine"

    backend.cancel(first.id)
    stopped = wait(backend, first.id, "cancelled", "failed", "succeeded")
    assert stopped.state == "cancelled" and "while running" in stopped.detail
    assert wait(backend, second.id, "succeeded", "failed").state == "succeeded"


def test_a_queued_job_can_be_cancelled_before_it_starts(backend, monkeypatch):
    runs(monkeypatch, "import time; time.sleep(60)")
    first = submit(backend)
    wait(backend, first.id, "running")
    runs(monkeypatch, "open('ran', 'w')")
    second = submit(backend)
    time.sleep(0.5)
    backend.cancel(second.id)
    done = wait(backend, second.id, "cancelled", "failed", "succeeded")
    assert done.state == "cancelled" and done.started is None and "before it started" in done.detail
    backend.cancel(first.id)
    wait(backend, first.id, "cancelled")


def test_a_finished_job_cannot_be_cancelled(backend, monkeypatch):
    runs(monkeypatch, "pass")
    job = wait(backend, submit(backend).id, "succeeded")
    with pytest.raises(jobs.JobError, match="already succeeded"):
        backend.cancel(job.id)


def test_a_job_whose_supervisor_vanished_is_failed_not_running(backend, monkeypatch):
    runs(monkeypatch, "pass")
    job = wait(backend, submit(backend).id, "succeeded")
    d = backend.root / job.id
    (d / "result.json").unlink()
    doc = json.loads((d / "job.json").read_text())
    (d / "job.json").write_text(json.dumps(doc | {"pid": 2**22 + 1}))  # no such process
    got = backend.get(job.id)
    assert got.state == "failed" and "without recording how it ended" in got.detail


def test_inside_a_job_the_job_id_is_set_and_runs_are_tagged_with_it(backend, monkeypatch, tmp_path):
    db = tmp_path / "mlflow.db"
    runs(monkeypatch, "import mlflow, os, sys; mlflow.set_tracking_uri(sys.argv[1]);"
                      "r = mlflow.start_run(); mlflow.end_run();"
                      "print(os.environ['MLOPS_JOB_ID'], r.info.run_id)")
    monkeypatch.setattr(local, "argv", lambda spec, a=local.argv: [*a(spec), f"sqlite:///{db}"])
    job = wait(backend, submit(backend).id, "succeeded", "failed")
    assert job.state == "succeeded", backend.logs(job.id)
    job_id, run_id = backend.logs(job.id).split()[-2:]
    assert job_id == job.id

    import mlflow

    assert mlflow.MlflowClient(f"sqlite:///{db}").get_run(run_id).data.tags[jobs.JOB_TAG] == job.id


def test_outside_a_job_nothing_is_tagged(monkeypatch):
    monkeypatch.delenv(jobs.JOB_ENV, raising=False)
    assert not JobContext().in_context()
    monkeypatch.setenv(jobs.JOB_ENV, "j-abc")
    assert JobContext().tags() == {"mlops.job": "j-abc"}


@pytest.mark.parametrize("bad", ["../../etc", "j-../x", "x-123", "j-nothere"])
def test_an_id_that_is_not_a_job_here_is_refused(backend, bad):
    with pytest.raises(jobs.JobError, match="no job"):
        backend.get(bad)


@pytest.mark.parametrize("kwargs,match", [
    ({"kind": "serve"}, "a job runs one of"),
    ({"kind": "train", "resources": jobs.Resources(cpus=4)}, "cpus and memory apply to a cloud backend"),
])
def test_submissions_the_local_backend_refuses(backend, kwargs, match):
    with pytest.raises(jobs.JobError, match=match):
        backend.submit(jobs.JobSpec(**({"submitted_by": "ana"} | kwargs)))
    assert not backend.list()


@pytest.mark.parametrize("res,match", [({"cpus": 0}, "more than 0"), ({"memory": "lots"}, "16g")])
def test_resources_are_checked_when_written(res, match):
    with pytest.raises(jobs.JobError, match=match):
        jobs.Resources(**res)


def test_the_command_is_a_list_so_an_argument_stays_an_argument():
    spec = jobs.JobSpec("train", ("--config", "x.yaml; rm -rf ~"), submitted_by="ana")
    assert spec.command() == ["mlops", "train", "--config", "x.yaml; rm -rf ~"]


def test_cli_submit_list_status_and_errors(backend, monkeypatch, capsys):
    runs(monkeypatch, "print('hello')")
    assert cli.main(["job", "submit", "train", "--", "--config", "c.yaml"]) == 0
    job = json.loads(capsys.readouterr().out)
    assert (job["kind"], job["args"]) == ("train", ["--config", "c.yaml"])
    wait(backend, job["id"], "succeeded")
    assert cli.main(["job", "list"]) == 0
    assert [j["id"] for j in json.loads(capsys.readouterr().out)] == [job["id"]]
    assert cli.main(["job", "logs", job["id"]]) == 0 and capsys.readouterr().out == "hello\n"
    assert cli.main(["job", "status", "j-nothere"]) == 2
    assert "no job" in capsys.readouterr().err
