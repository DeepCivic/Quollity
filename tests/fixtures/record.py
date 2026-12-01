"""A synthetic experimental record, written through the same writers the commands use.

For tests of anything that reads the record (the surface, annotation, reporting) and for
looking at the pages without real runs: `python -m tests.fixtures.record <dir>` then
`MLFLOW_TRACKING_URI=sqlite:///<dir>/mlflow.db quollity surface --evalsets-dir <dir>/evalsets`.
Every number in it is invented. Model names carry "fixture" so no page can pass it off as
a result. Nothing here runs a model, a tool server or GenAI-Perf.
"""

from __future__ import annotations

import json
import random
import shutil
import sys
from pathlib import Path
from typing import Any

import mlflow

FIXTURES = Path(__file__).parent
SCORERS = ("tool_selection", "argument_construction", "task_completion", "abstention")
EXPERIMENTS = ("fixture-train", "fixture-eval", "quantise", "perf")
BUILD = {"runtime": "llama.cpp", "tag": "fixture-build", "commit": "0" * 40}


def _cases(n: int = 12) -> list[dict[str, Any]]:
    out = []
    for i in range(1, n + 1):
        if i % 4 == 0:
            out.append({"id": f"abstain-{i:03d}", "input": f"What was the share price of fixture company {i} yesterday?", "servers": ["gleif"],
                        "dimension": "abstention", "expected": {"abstain": True, "forbidden_tools": ["search_entity"]}})
        else:
            lei = f"5493001KJTIIGC8Y{i:04d}"
            out.append({"id": f"lookup-{i:03d}", "input": f"Is the LEI {lei} valid? Answer valid or invalid.", "servers": ["gleif"],
                        "dimension": "tool_selection", "expected": {"tools": ["validate_lei"], "arguments": {"validate_lei": {"lei": lei}},
                                                                    "answers": ["valid", "invalid"], "answer_match": "any_of"}})
    return out


def write_evalsets(root: Path) -> Path:
    """Two sets: `fixture-set` (12 cases, none reviewed) and the three-case harness fixture."""
    d = root / "fixture-set"
    d.mkdir(parents=True, exist_ok=True)
    (d / "cases.jsonl").write_text("".join(json.dumps(c) + "\n" for c in _cases()))
    (d / "meta.yaml").write_text('schema_version: 1\nadjudicated: false\ngenerator: {model: none, prompt_sha256: none, date: "2026-11-13"}\n')
    shutil.copytree(FIXTURES / "evalset", root / "harness-fixture", dirs_exist_ok=True)
    return d


TRAIN_HASH = "a" * 32 + ".dir"


def write_data(root: Path) -> Path:
    """A `data/` with three sidecars: one the training run used, one never used, one unreadable."""
    (root / "sft").mkdir(parents=True, exist_ok=True)
    (root / "datasets").mkdir(parents=True, exist_ok=True)
    (root / "sft" / "fixture-sft.dvc").write_text(f"outs:\n- md5: {TRAIN_HASH}\n  size: 2048\n  nfiles: 2\n  hash: md5\n  path: fixture-sft\n")
    (root / "sft" / "fixture-sft").mkdir(exist_ok=True)
    (root / "datasets" / "fixture-unused.dvc").write_text("outs:\n- md5: " + "b" * 32 + "\n  size: 10\n  hash: md5\n  path: fixture-unused\n")
    (root / "datasets" / "fixture-broken.dvc").write_text("outs: []\n")
    return root


def write_notebooks(root: Path) -> Path:
    """A `notebooks/` with one shared notebook, a name that needs quoting, and a checkpoint copy never listed."""
    (root / "shared").mkdir(parents=True, exist_ok=True)
    (root / ".ipynb_checkpoints").mkdir(exist_ok=True)
    nb = '{"cells": [], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}\n'
    (root / "shared" / "explore.ipynb").write_text(nb)
    (root / "fixture loss curve.ipynb").write_text(nb)
    (root / ".ipynb_checkpoints" / "explore-checkpoint.ipynb").write_text(nb)
    return root


def _result(set_dir: Path, *, model: str, model_id: str, kind: str, p_ok: float, seed: int, joules: float | None):
    from quollity.eval import contract as K

    rng = random.Random(seed)
    samples = []
    for c in _cases():
        abstain = c["dimension"] == "abstention"
        ok = rng.random() < p_ok
        if abstain:
            scores: dict[str, float | str] = {"tool_selection": "n/a", "argument_construction": "n/a", "task_completion": "n/a", "abstention": 1.0 if ok else 0.0}
            failure = K.FailureClass.none if ok else K.FailureClass.no_abstention
        else:
            picked = ok or rng.random() < 0.6
            args_ok = picked and (ok or rng.random() < 0.5)
            scores = {"tool_selection": float(picked), "argument_construction": float(args_ok) if picked else "n/a",
                      "task_completion": float(ok), "abstention": "n/a"}
            failure = K.FailureClass.none if ok else (K.FailureClass.wrong_tool if not picked else K.FailureClass.bad_arguments if not args_ok else K.FailureClass.misread_result)
        calls = 0 if abstain and ok else rng.randint(1, 3)
        tok = rng.randint(180, 420)
        samples.append(K.SampleResult(sample_id=c["id"], scores=scores, failure=failure, tool_calls=calls,
                                      explanation=None if ok else f"fixture: {failure.value}",
                                      tokens={"input": tok - 60, "output": 60, "total": tok}, duration_seconds=round(rng.uniform(0.8, 3.0), 2)))
    aggregates = []
    for s in SCORERS:
        vals = [x.scores[s] for x in samples if isinstance(x.scores[s], float)]
        aggregates.append(K.Aggregate(scorer=s, metric="rate", value=sum(vals) / len(vals) if vals else 0.0, n=len(samples)))
        aggregates.append(K.Aggregate(scorer=s, metric="n_applicable", value=float(len(vals)), n=len(samples)))
    wall = sum(x.duration_seconds or 0 for x in samples)
    return K.EvalResult(
        model=K.ModelIdentity(model=model, hf_id="fixture/model", mlflow_model_id=model_id, lineage_kind=kind),
        dataset=K.DatasetIdentity(name=set_dir.name, path=str(set_dir), hash="sha256:" + "f" * 64, tracking="none", n_cases=len(samples), adjudicated=False),
        tools=[K.ToolEnvironment(server="io.fixture/gleif", version="0.0.0", tools=["validate_lei", "search_entity"], schema_digest="0" * 64)],
        framework=K.FrameworkIdentity(name="fixture", version="0"),
        scorers=[K.ScorerIdentity(name=s, version="1", dimension=s) for s in SCORERS],
        samples=samples, aggregates=aggregates,
        execution={"resource": {"wall_seconds": wall, "cpu_seconds": wall * 0.9, "peak_rss_bytes": 900_000_000, "energy_joules": joules,
                                "gpu_energy_joules": None, "energy_measured": joules is not None, "energy_instrument": "rapl" if joules is not None else "none"}},
    )


def _perf(tmp: Path, *, model: str, model_id: str, concurrency: int, joules_uj: int | None, monkey: dict[str, Any]) -> str:
    """`quollity perf` with GenAI-Perf replaced by its recorded export, and RAPL by a file."""
    from quollity import provenance
    from quollity.perf import bench, genai_perf

    rapl = tmp / "powercap" / "intel-rapl:0"
    if joules_uj is not None:
        rapl.mkdir(parents=True, exist_ok=True)
        (rapl / "energy_uj").write_text("0")
        (rapl / "max_energy_range_uj").write_text(str(10**12))
        (rapl / "name").write_text("package-0")
    monkey.setdefault("rapl", provenance._RAPL_ROOT)
    monkey.setdefault("profile", genai_perf.run_profile)
    provenance._RAPL_ROOT = tmp / ("powercap" if joules_uj is not None else "no-powercap")

    def fake_profile(cmd: list[str], artifact_dir: Path) -> Path:
        if joules_uj is not None:
            (rapl / "energy_uj").write_text(str(joules_uj))
        dst = artifact_dir / "stub" / genai_perf.EXPORT_FILE
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(FIXTURES / "perf" / genai_perf.EXPORT_FILE, dst)
        return dst

    genai_perf.run_profile = fake_profile
    try:
        return bench.bench(url="http://127.0.0.1:1", port=1, model=model, tokenizer="fixture", mlflow_model_id=model_id, server_pid=None,
                           concurrency=concurrency, requests=6, warmup=1, isl=32, osl=16, streaming=True, seed=0, experiment="perf",
                           artifact_dir=str(tmp / "perf-art" / f"{model}-c{concurrency}"))
    finally:
        provenance._RAPL_ROOT, genai_perf.run_profile = monkey["rapl"], monkey["profile"]


def seed(tmp: Path) -> dict[str, Any]:
    """Write the record under *tmp* and return the ids. Sets the tracking URI for the process."""
    from mlflow.entities import LoggedModelStatus

    from quollity import provenance
    from quollity.eval import record
    from quollity.quant.quantise import log_quantised_model

    tmp = Path(tmp).resolve()
    tmp.mkdir(parents=True, exist_ok=True)
    mlflow.set_tracking_uri(f"sqlite:///{tmp / 'mlflow.db'}")
    for name in EXPERIMENTS:  # artefacts beside the database, not in the caller's ./mlruns
        if mlflow.get_experiment_by_name(name) is None:
            mlflow.create_experiment(name, artifact_location=(tmp / "artifacts" / name).as_uri())
    set_dir = write_evalsets(tmp / "evalsets")
    write_data(tmp / "data")
    write_notebooks(tmp / "notebooks")
    ids: dict[str, Any] = {"evalsets_dir": str(tmp / "evalsets"), "data_dir": str(tmp / "data"), "tracking_uri": mlflow.get_tracking_uri()}

    mlflow.set_experiment("fixture-train")
    with mlflow.start_run(run_name="fixture-sft") as run:
        provenance.log_execution_conditions()
        mlflow.log_params({"cfg.model.id": "fixture/model", "cfg.lora.r": 8, "cfg.train.max_steps": 20})
        base = mlflow.create_external_model(name="base-fixture-model", model_type="hf-causal-lm", tags={
            "quollity.lineage.kind": "base", "quollity.lineage.parent": "", "quollity.hf.id": "fixture/model", "quollity.hf.revision": "0" * 40})
        for step, loss in enumerate((2.9, 2.4, 2.0, 1.8)):
            mlflow.log_metric("train_loss", loss, step=step)
        mlflow.log_metrics({"resource.wall_seconds": 61.0, "resource.cpu_seconds": 230.0, "resource.peak_rss_bytes": 1.9e9})
        adapter = mlflow.initialize_logged_model(name="fixture-sft-adapter", model_type="peft-lora-adapter", tags={
            "quollity.lineage.kind": "finetuned", "quollity.lineage.parent": base.model_id, "quollity.hf.base_id": "fixture/model",
            "quollity.hf.base_revision": "0" * 40, "quollity.dataset.hash": "md5:" + "a" * 32})
        mlflow.finalize_logged_model(adapter.model_id, LoggedModelStatus.READY)
        mlflow.set_tags({"quollity.model_id": adapter.model_id, "quollity.base_model_id": base.model_id,
                         "quollity.energy_measured": "false", "quollity.energy_instrument": "none",
                         "quollity.dataset.hash": TRAIN_HASH, "quollity.dataset.path": "data/sft/fixture-sft"})
        ids.update(train_run=run.info.run_id, base=base.model_id, adapter=adapter.model_id)

    mlflow.set_experiment("quantise")
    for method, size in (("Q8_0", 4096), ("Q4_K_M", 2304)):
        gguf = tmp / "gguf" / f"model-{method}.gguf"
        gguf.parent.mkdir(exist_ok=True)
        gguf.write_bytes(b"fixture, not a model\n" + b"\0" * size)
        with mlflow.start_run(run_name=f"quantise-{method}-fixture") as run:
            mlflow.log_params({"method": method, "outtype": "f16", "parent": adapter.model_id})
            mlflow.log_metrics({"gguf.bytes": float(gguf.stat().st_size), "gguf.intermediate_bytes": 8192.0, "resource.wall_seconds": 4.2})
            mid = log_quantised_model(gguf=gguf, method=method, parent=adapter.model_id, source_dir=tmp / "merged", build=BUILD,
                                      upload=False, name=f"fixture-{method.lower()}")
            mlflow.set_tags({"quollity.model_id": mid, "quollity.parent_model_id": adapter.model_id})
            ids[f"quant_{method}"] = mid
            ids[f"quant_run_{method}"] = run.info.run_id

    plan = (("base", "hf/fixture/model", base.model_id, "base", 0.45, None),
            ("finetuned", "hf/local", adapter.model_id, "finetuned", 0.8, 310.0),
            ("q8", "openai-api/llamacpp/fixture-q8", ids["quant_Q8_0"], "quantised", 0.78, 190.0),
            ("q4", "openai-api/llamacpp/fixture-q4", ids["quant_Q4_K_M"], "quantised", 0.62, 140.0))
    for i, (key, model, mid, kind, p_ok, joules) in enumerate(plan):
        ids[f"eval_{key}"] = record.attach(_result(set_dir, model=model, model_id=mid, kind=kind, p_ok=p_ok, seed=i, joules=joules), "fixture-eval")

    monkey: dict[str, Any] = {}
    ids["perf_q8"] = _perf(tmp, model="fixture-q8", model_id=ids["quant_Q8_0"], concurrency=1, joules_uj=2_940_000, monkey=monkey)
    ids["perf_q4"] = _perf(tmp, model="fixture-q4", model_id=ids["quant_Q4_K_M"], concurrency=1, joules_uj=None, monkey=monkey)
    return ids


if __name__ == "__main__":
    print(json.dumps(seed(Path(sys.argv[1])), indent=2))
