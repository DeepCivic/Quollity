"""Read the experimental record into the shapes the surface's pages show.

Everything here is a read of MLflow (runs, LoggedModels, the contract artefact) or of the
case sets on disk. Nothing is cached and nothing is stored by the surface: MLflow stays the
record (decision 5), so a page can never disagree with `mlflow ui` for longer than a reload.
"""

from __future__ import annotations

import json
from typing import Any

import mlflow
from mlflow.entities import ViewType

MAX_RUNS = 500

# Metrics worth showing in a list row, per kind of run. The detail view shows all of them.
_HEADLINE = {
    "training": ("train_loss", "resource.wall_seconds", "resource.energy_joules"),
    "evaluation": ("eval.successful_tasks", "eval.samples", "eval.tokens_per_successful_task", "eval.joules_per_successful_task"),
    "quantisation": ("gguf.bytes", "gguf.intermediate_bytes", "resource.wall_seconds"),
    "performance": ("perf.ttft_ms_avg", "perf.request_latency_ms_p95", "perf.output_token_throughput_tps_avg", "perf.joules_per_output_token"),
}


def run_kind(tags: dict[str, str], metrics: dict[str, float], params: dict[str, str]) -> str:
    """Which command wrote this run, from what it left behind (there is no kind tag to read)."""
    if "quollity.schema_version" in tags:
        return "evaluation"
    if "quollity.perf.model" in tags or any(k.startswith("perf.") for k in metrics):
        return "performance"
    if "quollity.parent_model_id" in tags or "gguf.bytes" in metrics:
        return "quantisation"
    if "quollity.base_model_id" in tags:
        return "training"
    return "other"


def _experiments() -> dict[str, str]:
    return {e.experiment_id: e.name for e in mlflow.search_experiments(view_type=ViewType.ACTIVE_ONLY)}


def _all_runs() -> list[Any]:
    exps = _experiments()
    if not exps:
        return []
    return mlflow.search_runs(experiment_ids=list(exps), output_format="list", max_results=MAX_RUNS, order_by=["attributes.start_time DESC"])


def _scorer_rates(metrics: dict[str, float]) -> dict[str, float]:
    return {k[len("eval."):-len(".rate")]: v for k, v in metrics.items() if k.startswith("eval.") and k.endswith(".rate")}


def run_summary(run: Any, experiments: dict[str, str]) -> dict[str, Any]:
    tags, metrics, params = run.data.tags, run.data.metrics, run.data.params
    kind = run_kind(tags, metrics, params)
    out: dict[str, Any] = {
        "run_id": run.info.run_id,
        "name": run.info.run_name,
        "experiment": experiments.get(run.info.experiment_id, run.info.experiment_id),
        "kind": kind,
        "status": run.info.status,
        "start_time": run.info.start_time,
        "end_time": run.info.end_time,
        "model_id": tags.get("quollity.model_id"),
        "dataset_hash": tags.get("quollity.dataset.hash"),
        # None when the run never said: absent is not the same as "not measured".
        "energy_measured": {"true": True, "false": False}.get(tags.get("quollity.energy_measured", "")),
        "energy_instrument": tags.get("quollity.energy_instrument"),
        "metrics": {k: metrics[k] for k in _HEADLINE.get(kind, ()) if k in metrics},
    }
    if kind == "evaluation":
        out["eval"] = {
            "model": tags.get("quollity.eval.model"),
            "dataset_path": tags.get("quollity.dataset.path"),
            "dataset_tracking": tags.get("quollity.dataset.tracking"),
            "adjudicated": {"true": True, "false": False}.get(tags.get("quollity.dataset.adjudicated", "")),
            "tools": tags.get("quollity.tools"),
            "failures": _json_tag(tags.get("quollity.eval.failures")),
            "rates": _scorer_rates(metrics),
            "compared_to": tags.get("quollity.compared_to"),
        }
    if kind == "performance":
        out["perf"] = {"model": tags.get("quollity.perf.model"), "url": tags.get("quollity.perf.url"),
                       "concurrency": params.get("concurrency"), "requests": params.get("requests"), "tool": params.get("tool")}
    return out


def _json_tag(value: str | None) -> Any:
    try:
        return json.loads(value) if value else None
    except json.JSONDecodeError:
        return None


def list_runs(kind: str | None = None) -> list[dict[str, Any]]:
    exps = _experiments()
    rows = [run_summary(r, exps) for r in _all_runs()]
    return [r for r in rows if kind is None or r["kind"] == kind]


def get_run(run_id: str) -> dict[str, Any]:
    run = mlflow.get_run(run_id)
    out = run_summary(run, _experiments())
    out.update({
        "params": dict(run.data.params),
        "all_metrics": dict(run.data.metrics),
        "tags": {k: v for k, v in run.data.tags.items() if not k.startswith("mlflow.")},
        "artifacts": _artifact_paths(run_id),
    })
    return out


def _artifact_paths(run_id: str, depth: int = 2) -> list[str]:
    client = mlflow.MlflowClient()
    out: list[str] = []

    def walk(path: str | None, left: int) -> None:
        for a in client.list_artifacts(run_id, path):
            if a.is_dir and left > 0:
                walk(a.path, left - 1)
            else:
                out.append(a.path + ("/" if a.is_dir else ""))

    walk(None, depth)
    return sorted(out)


def list_models() -> list[dict[str, Any]]:
    """Every LoggedModel with its lineage and the evaluation and perf runs that name it."""
    exps = _experiments()
    if not exps:
        return []
    models = mlflow.search_logged_models(experiment_ids=list(exps), output_format="list")
    runs = [run_summary(r, exps) for r in _all_runs()]
    by_model: dict[str, list[dict[str, Any]]] = {}
    for r in runs:
        if r["model_id"]:
            by_model.setdefault(r["model_id"], []).append(r)
    names = {m.model_id: m.name for m in models}
    out = []
    for m in sorted(models, key=lambda m: m.creation_timestamp or 0, reverse=True):
        tags = dict(m.tags or {})
        parent = tags.get("quollity.lineage.parent") or None
        mine = by_model.get(m.model_id, [])
        out.append({
            "model_id": m.model_id,
            "name": m.name,
            "experiment": exps.get(m.experiment_id, m.experiment_id),
            "kind": tags.get("quollity.lineage.kind"),
            "parent": parent,
            "parent_name": names.get(parent) if parent else None,
            "parent_unresolved": tags.get("quollity.lineage.parent_unresolved") == "true",
            "created": m.creation_timestamp,
            "status": str(m.status),
            "hf_id": tags.get("quollity.hf.id") or tags.get("quollity.hf.base_id"),
            "hf_revision": tags.get("quollity.hf.revision") or tags.get("quollity.hf.base_revision"),
            "dataset_hash": tags.get("quollity.dataset.hash"),
            "quant": {"method": tags.get("quollity.quant.method"), "build": tags.get("quollity.quant.build"),
                      "gguf_bytes": _int(tags.get("quollity.gguf.bytes")), "gguf_sha256": tags.get("quollity.gguf.sha256")}
            if tags.get("quollity.lineage.kind") == "quantised" else None,
            "tags": tags,
            "evaluations": [r for r in mine if r["kind"] == "evaluation"],
            "performance": [r for r in mine if r["kind"] == "performance"],
        })
    return out


def _int(v: str | None) -> int | None:
    try:
        return int(v) if v is not None else None
    except ValueError:
        return None


def get_evaluation(run_id: str) -> dict[str, Any]:
    """The contract record of one evaluation run, plus reviewer annotations if any."""
    from quollity.eval import annotate
    from quollity.eval.compare import load_result

    result = load_result(run_id)
    doc = result.model_dump(mode="json")
    doc["run_id"] = run_id
    doc["failure_counts"] = result.failure_counts()
    doc["annotations"] = annotate.load(run_id)
    return doc


def compare_runs(run_a: str, run_b: str) -> dict[str, Any]:
    from quollity.eval.compare import compare, load_result

    return compare(load_result(run_a), load_result(run_b))


# --- Projects (decision 54) -------------------------------------------------------------------

def list_projects() -> list[dict[str, Any]]:
    """Active experiments, newest first. On the team server: those of the chosen workspace that
    the signed-in person may read, as MLflow filters them."""
    exps = mlflow.MlflowClient().search_experiments(view_type=ViewType.ACTIVE_ONLY, max_results=1000,
                                                    order_by=["creation_time DESC"])
    return [{"experiment_id": e.experiment_id, "name": e.name, "created": e.creation_time,
             "updated": e.last_update_time} for e in exps]


def create_project(name: str) -> dict[str, Any]:
    eid = mlflow.MlflowClient().create_experiment(name)
    return {"experiment_id": eid, "name": name}


def job_runs() -> dict[str, list[str]]:
    """Job id -> the ids of the runs it started, from the quollity.job tag (decision 60). One search."""
    exps = _experiments()
    if not exps:
        return {}
    runs = mlflow.search_runs(experiment_ids=list(exps), output_format="list", max_results=MAX_RUNS,
                              filter_string="tags.`quollity.job` LIKE 'j-%'")
    out: dict[str, list[str]] = {}
    for r in runs:
        out.setdefault(r.data.tags["quollity.job"], []).append(r.info.run_id)
    return out


def team_identity(tracking_uri: str) -> dict[str, Any]:
    """Who MLflow thinks is signed in, and the workspaces they may use. Through MLflow's own HTTP
    helper, so the forwarded identity is added the same way as for every other call."""
    from mlflow.utils.rest_utils import MlflowHostCreds, http_request, verify_rest_response

    creds = MlflowHostCreds(tracking_uri)

    def get(endpoint: str) -> dict[str, Any]:
        r = http_request(creds, endpoint, "GET", max_retries=0)
        return verify_rest_response(r, endpoint).json()

    user = get("/api/2.0/mlflow/users/current")["user"]
    workspaces = [w["name"] for w in get("/api/3.0/mlflow/workspaces").get("workspaces", [])]
    return {"user": user["username"], "is_admin": bool(user.get("is_admin")), "workspaces": workspaces}
