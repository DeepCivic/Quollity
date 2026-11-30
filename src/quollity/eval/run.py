"""`quollity eval`: run a pack's task with Inspect and leave a contract-shaped record in MLflow.

The pack (`--pack`, else the case set's meta.yaml `pack`, else mcp-tool-use) supplies the task, its tool
environments and its scorer identities; nothing here knows what kind of task it is (decision 40).
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
from typing import Any

from quollity import data, provenance, roles, tracking
from quollity.eval import cases as C

DEFAULT_EXPERIMENT = "mcp-eval"
DEFAULT_LOG_DIR = "runs/inspect-logs"


def evaluate(
    *,
    dataset: str,
    model: str,
    servers: str = "gleif,ausecon",
    model_args: dict[str, Any] | None = None,
    limit: int | None = None,
    sample: int | None = None,
    epochs: int = 1,
    message_limit: int = 20,
    experiment: str = DEFAULT_EXPERIMENT,
    log_dir: str = DEFAULT_LOG_DIR,
    allow_unadjudicated: bool = False,
    allow_untracked: bool = False,
    mlflow_model_id: str | None = None,
    tracing: bool = True,
    pack: str | None = None,
) -> str:
    uri = tracking.configure()
    # inspect-mlflow reads these at eval start; set them before Inspect loads its hooks.
    os.environ["MLFLOW_TRACKING_URI"] = uri
    os.environ["MLFLOW_EXPERIMENT_NAME"] = experiment
    os.environ.setdefault("MLFLOW_INSPECT_TRACING", "true" if tracing else "false")
    os.environ.setdefault("MLFLOW_INSPECT_LOG_ARTIFACTS", "true")

    if sample and limit:
        raise ValueError("--sample and --limit both choose which cases run; pass one")
    case_list = C.load_cases(dataset)
    cases_file = Path(dataset) / C.CASES_FILE if Path(dataset).is_dir() else Path(dataset)
    identity = data.resolve_or_hash(cases_file, allow_untracked=allow_untracked)
    chosen = roles.pack(pack or (C.read_meta(dataset) or {}).get("pack") or roles.DEFAULT_PACK)
    hooks = chosen.hooks()
    options = {"servers": servers, "message_limit": message_limit, "allow_unadjudicated": allow_unadjudicated}
    envs = hooks.environments(options)

    from inspect_ai import eval as inspect_eval

    # Imported here, not at the top: record needs inspect_ai, and `quollity` imports this module just to
    # register the subcommand, so a top-level import broke every command on a base install (R14).
    from quollity.eval import record

    task = hooks.inspect_task(dataset, options)
    # Energy and resource use of the whole evaluation (model, harness and any local tool or
    # model server on this machine, since RAPL is package-wide); decision 5 and phase 6.
    from quollity.perf.energy import EnergySampler

    with provenance.ResourceMeter() as meter, EnergySampler() as sampler:
        logs = inspect_eval(
            task, model=model, model_args=model_args or {}, limit=limit, sample_id=C.stratified_ids(case_list, sample) if sample else None,
            epochs=epochs, log_dir=log_dir, display="plain"
        )
    log = logs[0]
    if log.status != "success":
        raise RuntimeError(f"inspect eval ended with status {log.status}: {log.error.message if log.error else ''}")
    result = record.build(
        log, dataset_path=dataset, identity=identity, cases=case_list, tools=envs, mlflow_model_id=mlflow_model_id,
        resource=record.resource_block(meter, sampler), pack=chosen.name,
    )
    run_id = record.attach(result, experiment, pack=chosen.name)
    print(f"run_id={run_id} pack={chosen.ref} eval_id={log.eval.eval_id} samples={len(result.samples)} failures={result.failure_counts()}")
    for a in result.aggregates:
        if a.metric == "rate":
            print(f"  {a.scorer}: {a.value:.3f}")
    return run_id


def _parse_model_args(items: list[str] | None) -> dict[str, Any]:
    """KEY=VALUE pairs. 'true'/'false' become booleans: Inspect's hf/ provider tests flags like do_sample for
    truth, and the string "false" is true. '@path' becomes the file's text: chat_template takes the template
    itself, not a path (the Phi template, decision 36)."""
    out: dict[str, Any] = {}
    for item in items or []:
        k, _, v = item.partition("=")
        if v.lower() in ("true", "false"):
            out[k] = v.lower() == "true"
        elif v.startswith("@"):
            out[k] = Path(v[1:]).read_text()
        else:
            out[k] = v
    return out


def register(subparsers: argparse._SubParsersAction, name: str) -> None:
    p = subparsers.add_parser(name, help="evaluate a model on a case set with a task pack (MCP tool use by default); record to MLflow")
    p.add_argument("--pack", default=None, help=f"task pack; default is the set's meta.yaml `pack`, else {roles.DEFAULT_PACK}")
    p.add_argument("--dataset", required=True, help="case set directory (cases.jsonl + meta.yaml) or a cases.jsonl")
    p.add_argument("--model", required=True, help="Inspect model string, e.g. hf/HuggingFaceTB/SmolLM2-135M-Instruct")
    p.add_argument("--servers", default="gleif,ausecon", help="comma-separated tool environment keys ('' for none)")
    p.add_argument("-M", dest="model_args", action="append", metavar="KEY=VALUE", help="model arg, e.g. -M model_path=runs/merged")
    p.add_argument("--limit", type=int, default=None, help="the first N cases of the file (a few kinds only on assemble-v1)")
    p.add_argument("--sample", type=int, default=None, help="N cases spread evenly across the case kinds, the same N each time")
    p.add_argument("--epochs", type=int, default=1)
    p.add_argument("--message-limit", type=int, default=20)
    p.add_argument("--experiment", default=DEFAULT_EXPERIMENT)
    p.add_argument("--log-dir", default=DEFAULT_LOG_DIR)
    p.add_argument("--mlflow-model-id", default=None, help="LoggedModel id of the model under test, for lineage")
    p.add_argument("--allow-unadjudicated", action="store_true", help="run a case set nobody has reviewed")
    p.add_argument("--allow-untracked", action="store_true", help="run a case set DVC does not track (tagged tracking=none)")
    p.add_argument("--no-tracing", action="store_true", help="skip MLflow traces (inspect-mlflow)")
    p.set_defaults(
        func=lambda a: (
            evaluate(
                dataset=a.dataset, model=a.model, servers=a.servers, model_args=_parse_model_args(a.model_args),
                limit=a.limit, sample=a.sample, epochs=a.epochs, message_limit=a.message_limit, experiment=a.experiment,
                log_dir=a.log_dir, allow_unadjudicated=a.allow_unadjudicated, allow_untracked=a.allow_untracked,
                mlflow_model_id=a.mlflow_model_id, tracing=not a.no_tracing, pack=a.pack,
            )
            and 0
        )
    )
