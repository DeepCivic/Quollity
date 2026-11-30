"""Turn an Inspect log into the result contract and attach it to the MLflow run.

inspect-mlflow creates a run per task tagged inspect.eval_id; this finds that run and adds
the contract JSON, a per-sample table, flat tags and the execution conditions. If the
bridge did not create a run (it is a third-party package against a dev MLflow), one is
created here, so the record exists either way (decision 6).
"""

from __future__ import annotations

import json
from importlib.metadata import version as pkg_version
from pathlib import Path
from typing import Any

import mlflow
from inspect_ai.log import EvalLog, EvalSample
from inspect_ai.model import ChatMessageAssistant
from inspect_ai.scorer import CORRECT, NOANSWER

from quollity import provenance, roles, tracking
from quollity.data import DatasetRevision, UntrackedFile
from quollity.eval import cases as C
from quollity.eval import contract_v2
from quollity.eval.contract import (
    ARTIFACT_PATH,
    Aggregate,
    DatasetIdentity,
    EvalResult,
    FailureClass,
    FrameworkIdentity,
    ModelIdentity,
    SampleResult,
    ScorerIdentity,
    ToolEnvironment,
)

SAMPLES_TABLE = "evaluation/samples.json"


def _tool_call_count(sample: EvalSample) -> int:
    n = 0
    for m in sample.messages or []:
        if isinstance(m, ChatMessageAssistant) and m.tool_calls:
            n += sum(1 for tc in m.tool_calls if tc.function != "submit")
    return n


def _tokens(sample: EvalSample) -> dict[str, int]:
    usage = sample.model_usage or {}
    return {
        "input": sum(u.input_tokens or 0 for u in usage.values()),
        "output": sum(u.output_tokens or 0 for u in usage.values()),
        "total": sum(u.total_tokens or 0 for u in usage.values()),
    }


def _score_value(v: Any) -> float | str:
    if v == CORRECT:
        return 1.0
    if v == NOANSWER:
        return "n/a"
    if isinstance(v, (int, float)):
        return float(v)
    return 0.0 if isinstance(v, str) else str(v)


def _failure(sample: EvalSample) -> FailureClass:
    if sample.error is not None:
        return FailureClass.runtime_error
    if sample.limit is not None:
        return FailureClass.limit_exceeded
    for sc in (sample.scores or {}).values():
        f = (sc.metadata or {}).get("failure")
        if f and f != FailureClass.none.value:
            return FailureClass(f)
    if any(sc.value not in (CORRECT, NOANSWER) for sc in (sample.scores or {}).values()):
        return FailureClass.unclassified
    return FailureClass.none


def sample_result(sample: EvalSample, log_location: str | None) -> SampleResult:
    scores = {name: _score_value(sc.value) for name, sc in (sample.scores or {}).items()}
    explanations = [sc.explanation for sc in (sample.scores or {}).values() if sc.explanation]
    return SampleResult(
        sample_id=str(sample.id),
        epoch=sample.epoch,
        scores=scores,
        failure=_failure(sample),
        explanation="; ".join(explanations)[:1000] or None,
        trace_ref=f"{log_location}#{sample.id}/{sample.epoch}" if log_location else None,
        tool_calls=_tool_call_count(sample),
        tokens=_tokens(sample),
        duration_seconds=sample.total_time,
        error=sample.error.message if sample.error else None,
    )


def dataset_identity(path: str | Path, identity: DatasetRevision | UntrackedFile, cases: list[C.Case]) -> DatasetIdentity:
    meta = C.read_meta(path) or {}
    if isinstance(identity, DatasetRevision):
        digest, tracking_kind = identity.hash, "dvc"
    else:
        digest, tracking_kind = f"sha256:{identity.sha256}", "none"
    return DatasetIdentity(
        name=C.set_dir(path).name,
        path=str(path),
        hash=digest,
        tracking=tracking_kind,
        n_cases=len(cases),
        adjudicated=C.is_adjudicated(path, cases),
        meta=meta,
    )


def model_identity(log: EvalLog, mlflow_model_id: str | None) -> ModelIdentity:
    model = log.eval.model
    args = dict(log.eval.model_args or {})
    hf_id = model.split("/", 1)[1] if model.startswith("hf/") else None
    kind = None
    if mlflow_model_id:
        lm = mlflow.get_logged_model(mlflow_model_id)
        kind = (lm.tags or {}).get("quollity.lineage.kind")
        hf_id = hf_id or (lm.tags or {}).get("quollity.hf.base_id")
    return ModelIdentity(
        model=model,
        hf_id=hf_id,
        hf_revision=args.get("revision"),
        mlflow_model_id=mlflow_model_id,
        lineage_kind=kind,
        generate_config={k: v for k, v in log.eval.config.model_dump(exclude_none=True).items()} | ({"model_args": args} if args else {}),
    )


def resource_block(meter: Any, sampler: Any) -> dict[str, Any]:
    """Resource and energy use of the evaluation, for `execution.resource` in the contract."""
    return {
        "wall_seconds": meter.wall_seconds,
        "cpu_seconds": meter.cpu_seconds,
        "peak_rss_bytes": meter.peak_rss_bytes,
        "energy_joules": sampler.joules,
        "gpu_energy_joules": sampler.gpu_joules,
        "energy_measured": sampler.measured,
        "energy_instrument": sampler.instrument,
    }


def cost_metrics(result: EvalResult) -> dict[str, float]:
    """Per-successful-task costs: a task succeeded when no scorer assigned a failure class.

    Tokens and tool calls are always available; joules only when energy was measured.
    A model that retries or calls tools needlessly pays here even if it is faster per token.
    """
    ok = [s for s in result.samples if s.failure == FailureClass.none]
    n = len(ok)
    m: dict[str, float] = {"eval.successful_tasks": float(n), "eval.samples": float(len(result.samples))}
    if not n:
        return m
    m["eval.tokens_per_successful_task"] = sum(s.tokens.get("total", 0) for s in result.samples) / n
    m["eval.tool_calls_per_successful_task"] = sum(s.tool_calls for s in result.samples) / n
    res = result.execution.get("resource") or {}
    if res.get("energy_joules") is not None:
        m["eval.joules_per_successful_task"] = float(res["energy_joules"]) / n
    if res.get("wall_seconds") is not None:
        m["eval.seconds_per_successful_task"] = float(res["wall_seconds"]) / n
    return m


def build(
    log: EvalLog,
    *,
    dataset_path: str | Path,
    identity: DatasetRevision | UntrackedFile,
    cases: list[C.Case],
    tools: list[ToolEnvironment],
    mlflow_model_id: str | None = None,
    resource: dict[str, Any] | None = None,
    pack: str = roles.DEFAULT_PACK,
) -> EvalResult:
    aggregates = []
    if log.results:
        for es in log.results.scores:
            for mname, m in es.metrics.items():
                aggregates.append(Aggregate(scorer=es.name, metric=mname, value=float(m.value), n=log.results.completed_samples))
    scorer_ids: list[ScorerIdentity] = roles.pack(pack).hooks().scorer_identities()
    return EvalResult(
        model=model_identity(log, mlflow_model_id),
        dataset=dataset_identity(dataset_path, identity, cases),
        tools=tools,
        framework=FrameworkIdentity(
            name="inspect_ai",
            version=pkg_version("inspect-ai"),
            eval_id=log.eval.eval_id,
            run_id=log.eval.run_id,
            log_file=log.location,
        ),
        scorers=scorer_ids,
        samples=[sample_result(s, log.location) for s in (log.samples or [])],
        aggregates=aggregates,
        execution={**json.loads(provenance.as_json(provenance.capture())), **({"resource": resource} if resource else {})},
    )


def find_run(eval_id: str) -> str | None:
    runs = mlflow.search_runs(
        search_all_experiments=True, filter_string=f"tags.`inspect.eval_id` = '{eval_id}'", output_format="list"
    )
    return runs[0].info.run_id if runs else None


ADAPTER = "inspect-ai"
TAG_PACK = "quollity.pack"
TAG_ADAPTER = "quollity.adapter.evaluate"


def to_v2(result: EvalResult, pack: str = roles.DEFAULT_PACK) -> contract_v2.EvalResult:
    """The version 2 record for the same run, with the pack's facet if it has one (decision 41)."""
    chosen = roles.pack(pack)
    make_facet = getattr(chosen.hooks(), "facet", None)
    return contract_v2.from_v1(result, pack=chosen, adapter=roles.adapter(ADAPTER), facet=make_facet(result) if make_facet else None)


def attach(result: EvalResult, experiment: str, pack: str = roles.DEFAULT_PACK) -> str:
    """Write the contract onto the run for this eval (creating one if needed); return run id."""
    tracking.configure()
    # Derived before anything is written: a pack whose facet cannot be built must not leave a run that
    # carries version 1 and no version 2.
    result_v2 = to_v2(result, pack)
    run_id = find_run(result.framework.eval_id) if result.framework.eval_id else None
    if run_id is None:
        mlflow.set_experiment(experiment)
    with mlflow.start_run(run_id=run_id, run_name=None if run_id else f"eval-{result.dataset.name}") as run:
        provenance.log_execution_conditions()
        mlflow.log_dict(result.model_dump(mode="json"), ARTIFACT_PATH)
        mlflow.log_dict(result_v2.model_dump(mode="json"), contract_v2.ARTIFACT_PATH)
        rows = [
            {"sample_id": s.sample_id, "epoch": s.epoch, "failure": s.failure.value, "tool_calls": s.tool_calls,
             "tokens_total": s.tokens.get("total", 0), "duration_seconds": s.duration_seconds, **{f"score.{k}": v for k, v in s.scores.items()}}
            for s in result.samples
        ]
        if rows:
            mlflow.log_table(data={k: [r.get(k) for r in rows] for k in rows[0]}, artifact_file=SAMPLES_TABLE)
        mlflow.log_metrics({f"eval.{a.scorer}.{a.metric}": a.value for a in result.aggregates})
        mlflow.log_metrics(cost_metrics(result))
        res = result.execution.get("resource") or {}
        if res:
            mlflow.log_metrics({f"resource.{k}": float(v) for k, v in res.items() if isinstance(v, (int, float)) and not isinstance(v, bool)})
            mlflow.set_tags({"quollity.energy_measured": str(bool(res.get("energy_measured"))).lower(),
                             "quollity.energy_instrument": str(res.get("energy_instrument") or "none")})
        tags = {
            "quollity.schema_version": str(result.schema_version),
            # Which rules produced this record. The v1 contract has no field for them (decision 7: no edits).
            TAG_PACK: roles.pack(pack).ref,
            TAG_ADAPTER: roles.adapter(ADAPTER).ref,
            "quollity.dataset.path": result.dataset.path,
            "quollity.dataset.hash": result.dataset.hash,
            "quollity.dataset.tracking": result.dataset.tracking,
            "quollity.dataset.adjudicated": str(result.dataset.adjudicated).lower(),
            "quollity.tools": ",".join(f"{t.server}@{t.version}" for t in result.tools) or "none",
            "quollity.eval.model": result.model.model,
            "quollity.eval.failures": json.dumps(result.failure_counts(), sort_keys=True),
        }
        if result.model.mlflow_model_id:
            tags["quollity.model_id"] = result.model.mlflow_model_id
        mlflow.set_tags(tags)
        return run.info.run_id
