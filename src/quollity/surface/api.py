"""The BFF: JSON over the record for the pages, and the two writes a reviewer makes.

Reads come from MLflow and the case sets through `queries` and `evalsets`. Connections are read
from connections.yaml and tested on request; datasets from the `.dvc` sidecars under data/. The only writes
are adjudication verdicts into a case set (decision 12) and reviewer annotations onto an
evaluation run (decision 17), both through the same functions the CLI uses, and creating a
project (an MLflow experiment).

By itself the surface has no authentication and binds to loopback (decision 15). For a team
(decision 54) it runs behind oauth2-proxy with `--team-server`: each request's token is passed
on to the team MLflow server (`forward`), which decides what that person may see and do. The
surface still stores nothing.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import quollity
from quollity import tracking
from quollity.surface import evalsets, queries


class VerdictIn(BaseModel):
    id: str
    verdict: Literal["accept", "edit", "reject", "flag"]
    note: str | None = None
    expected: dict[str, Any] | None = None
    input: str | None = None


# A reviewer is typed only off the team server. On it, every write records the signed-in person
# (backlog R9), so a sent name is ignored rather than trusted.
class VerdictsIn(BaseModel):
    reviewer: str | None = None
    verdicts: list[VerdictIn] = Field(min_length=1)


class ReviewerIn(BaseModel):
    reviewer: str | None = None


class JobIn(BaseModel):
    kind: str
    # As typed on the page, split like a shell would split it but never run by one (shlex).
    args: str = ""
    backend: Literal["local", "cloud"] = "local"
    gpus: str | None = None   # cloud only, as the rest below
    infra: str | None = None
    spot: bool = False


class ProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=500)


class AnnotationIn(BaseModel):
    sample_id: str
    epoch: int = 1
    judgement: Literal["agree", "scorer_wrong", "case_wrong"]
    reviewer: str | None = None
    note: str | None = None
    trace_id: str | None = None


def _not_found(fn, *args, **kwargs):
    """Map "no such run / set / sample" from the layers below onto 404, bad input onto 400."""
    from mlflow.exceptions import MlflowException

    try:
        return fn(*args, **kwargs)
    except (FileNotFoundError, KeyError) as e:
        raise HTTPException(404, str(e).strip("'\"")) from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except MlflowException as e:
        code = str(e.error_code)
        # The team server's refusals are the person's, not bad input: pass them through as such.
        status = (404 if "RESOURCE_DOES_NOT_EXIST" in code else 403 if "PERMISSION_DENIED" in code
                  else 401 if "UNAUTHENTICATED" in code else 409 if "RESOURCE_ALREADY_EXISTS" in code else 400)
        raise HTTPException(status, e.message) from e


def create_app(*, evalsets_dir: Path | None = None, static_dir: Path | None = None, team: bool = False,
               data_dir: Path | None = None, notebooks_dir: Path | None = None, notebooks_url: str | None = None) -> FastAPI:
    uri = tracking.configure()
    sets_root = Path(evalsets_dir) if evalsets_dir else evalsets.default_root()
    app = FastAPI(title="quollity surface", docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)
    if team:
        from quollity.surface import forward

        forward.install(app)

    def reviewer(sent: str | None) -> str:
        """Who a write is recorded under: the signed-in person on the team server, else the typed name."""
        if team:
            # MLflow, which verified the forwarded token, says who this is; a refusal passes through (401).
            return _not_found(queries.team_identity, uri)["user"]
        if not sent or not sent.strip():
            raise HTTPException(422, "name the reviewer")
        return sent.strip()

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"versions": quollity.versions(), "upstream": quollity.UPSTREAM, "tracking_uri": uri, "evalsets_dir": str(sets_root),
                "ui_built": bool(static_dir and (static_dir / "index.html").is_file())}

    @app.get("/api/runs")
    def runs(kind: str | None = None) -> list[dict[str, Any]]:
        return queries.list_runs(kind)

    @app.get("/api/runs/{run_id}")
    def run(run_id: str) -> dict[str, Any]:
        return _not_found(queries.get_run, run_id)

    @app.get("/api/models")
    def models() -> list[dict[str, Any]]:
        return queries.list_models()

    @app.get("/api/evaluations/{run_id}")
    def evaluation(run_id: str) -> dict[str, Any]:
        return _not_found(queries.get_evaluation, run_id)

    @app.get("/api/compare")
    def compare(a: str, b: str) -> dict[str, Any]:
        return _not_found(queries.compare_runs, a, b)

    @app.post("/api/evaluations/{run_id}/annotations")
    def annotate(run_id: str, body: AnnotationIn) -> dict[str, Any]:
        from quollity.eval import annotate as A

        return _not_found(A.annotate, run_id, body.sample_id, judgement=body.judgement, reviewer=reviewer(body.reviewer),
                          note=body.note, epoch=body.epoch, trace_id=body.trace_id)

    @app.get("/api/evalsets")
    def sets() -> list[dict[str, Any]]:
        return evalsets.list_sets(sets_root)

    @app.get("/api/evalsets/{name}")
    def one_set(name: str, registry: bool = False) -> dict[str, Any]:
        return _not_found(evalsets.get_set, sets_root, name, registry)

    @app.post("/api/evalsets/{name}/verdicts")
    def verdicts(name: str, body: VerdictsIn) -> dict[str, Any]:
        from quollity.eval import adjudicate

        path = _not_found(evalsets.resolve, sets_root, name)
        st = _not_found(adjudicate.apply_verdicts, path, [v.model_dump(exclude_none=True) for v in body.verdicts], reviewer(body.reviewer))
        return st.as_dict()

    @app.post("/api/evalsets/{name}/finalise")
    def finalise(name: str, body: ReviewerIn) -> dict[str, Any]:
        from quollity.eval import adjudicate

        path = _not_found(evalsets.resolve, sets_root, name)
        try:
            return adjudicate.finalise(path, reviewer(body.reviewer)).as_dict()
        except ValueError as e:  # cases still pending: a conflict with the set's state, not bad input
            raise HTTPException(409, str(e)) from e

    # Jobs (decision 60): the local backend's own files are the state; the surface only reads them
    # and asks the backend to submit or cancel. On the team server the submitter is the signed-in person.
    def _jobs(fn, *args):
        from quollity import jobs

        try:
            return fn(*args)
        except jobs.JobError as e:
            raise HTTPException(404 if str(e).startswith("no job") else 400, str(e)) from e

    @app.get("/api/jobs")
    def job_list() -> list[dict[str, Any]]:
        from quollity import jobs

        linked = _not_found(queries.job_runs)
        return [j.as_dict() | {"runs": linked.get(j.id, [])} for j in _jobs(jobs.all_jobs)]

    @app.post("/api/jobs", status_code=201)
    def job_submit(body: JobIn) -> dict[str, Any]:
        import shlex

        from quollity import jobs

        try:
            args = tuple(shlex.split(body.args))
        except ValueError as e:  # an unclosed quote
            raise HTTPException(400, f"arguments: {e}") from e
        who = {"submitted_by": reviewer(None)} if team else {}
        res = {"accelerators": body.gpus or None, "infra": body.infra or None, "use_spot": True if body.spot else None}
        return _jobs(lambda: jobs.backend(body.backend).submit(
            jobs.JobSpec(body.kind, args, jobs.Resources(**res), **who))).as_dict() | {"runs": []}

    @app.get("/api/jobs/{job_id}/log")
    def job_log(job_id: str, tail: int | None = None) -> dict[str, Any]:
        from quollity import jobs

        return {"id": job_id, "log": _jobs(lambda: jobs.locate(job_id).logs(job_id, tail))}

    @app.post("/api/jobs/{job_id}/cancel")
    def job_cancel(job_id: str) -> dict[str, Any]:
        from quollity import jobs

        return _jobs(lambda: jobs.locate(job_id).cancel(job_id)).as_dict()

    # Team and projects (decision 54). A project is an MLflow experiment; on the team server it lives
    # in the workspace the page chose, and MLflow decides whether this person may list or create it.
    @app.get("/api/team")
    def team_info() -> dict[str, Any]:
        if not team:
            return {"team": False}
        from quollity.surface import queries as Q

        return {"team": True, **_not_found(Q.team_identity, uri)}

    @app.get("/api/projects")
    def projects() -> list[dict[str, Any]]:
        return _not_found(queries.list_projects)

    @app.post("/api/projects", status_code=201)
    def create_project(body: ProjectIn) -> dict[str, Any]:
        return _not_found(queries.create_project, body.name.strip())

    # Datasets (decision 63): the sidecars under data/, DVC's remote, ingest contracts and the runs that
    # used each dataset, through the same function as `quollity data list`. Nothing is written.
    @app.get("/api/datasets")
    def datasets() -> dict[str, Any]:
        from quollity import datasets as D

        return _not_found(D.listing, data_dir)

    # Notebooks (decision 66): a link into the team's JupyterHub and the notebooks on this machine's disk.
    # The surface starts nothing; `quollity notebook` and the hub do.
    @app.get("/api/notebooks")
    def notebooks() -> dict[str, Any]:
        from quollity import notebook as N

        return N.listing(notebooks_dir, notebooks_url)

    # Connections (decision 52): what each is and whether it answers. Option values are an
    # allowlist of non-secret settings, and credentials appear as "set or not", never read out.
    @app.get("/api/connections")
    def conns() -> list[dict[str, Any]]:
        from quollity import connections

        return [c.public() for c in _not_found(connections.load).values()]

    @app.get("/api/connections/{name}/test")
    def conn_test(name: str) -> dict[str, Any]:
        from quollity import connections

        # A broken file is bad input (400); only a name the file does not hold is 404.
        conns = _not_found(connections.load)
        if name not in conns:
            raise HTTPException(404, f"no connection named {name!r}")
        return {"name": name, **connections.test(conns[name])}

    @app.get("/api/{rest:path}", include_in_schema=False)
    def api_404(rest: str) -> None:
        raise HTTPException(404, f"no such endpoint: /api/{rest}")

    if static_dir and (static_dir / "index.html").is_file():
        app.mount("/assets", StaticFiles(directory=static_dir / "assets"), name="assets")

        # Client-side routes (/evaluation/<id>) must load the app, so anything that is not
        # the API or a built asset gets index.html.
        @app.get("/{rest:path}", include_in_schema=False)
        def spa(rest: str) -> FileResponse:
            return FileResponse(static_dir / "index.html")

    return app
