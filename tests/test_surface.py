"""The BFF over a seeded record: every page's read, the two writes, and what is refused."""

import pytest
from fastapi.testclient import TestClient

from quollity.eval import cases as C
from tests.fixtures import record


@pytest.fixture(scope="module")
def seeded(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("record")
    mp = pytest.MonkeyPatch()
    mp.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp / 'mlflow.db'}")
    ids = record.seed(tmp)
    from quollity.surface.api import create_app

    yield TestClient(create_app(evalsets_dir=tmp / "evalsets")), ids, tmp
    mp.undo()


def test_health_names_the_record(seeded):
    client, ids, _ = seeded
    h = client.get("/api/health").json()
    assert h["tracking_uri"] == ids["tracking_uri"] and set(h["upstream"]) >= {"dvc", "mlflow"} and h["ui_built"] is False


def test_runs_are_classified_by_what_they_recorded(seeded):
    client, ids, _ = seeded
    runs = client.get("/api/runs").json()
    kinds = {r["run_id"]: r["kind"] for r in runs}
    assert kinds[ids["train_run"]] == "training" and kinds[ids["eval_base"]] == "evaluation"
    assert kinds[ids["quant_run_Q8_0"]] == "quantisation" and kinds[ids["perf_q8"]] == "performance"
    assert {r["kind"] for r in client.get("/api/runs", params={"kind": "performance"}).json()} == {"performance"}
    detail = client.get(f"/api/runs/{ids['perf_q8']}").json()
    assert detail["params"]["concurrency"] == "1" and "perf/energy_samples.json" in detail["artifacts"]
    assert client.get("/api/runs/nope").status_code == 404


def test_energy_not_measured_is_never_a_number(seeded):
    client, ids, _ = seeded
    by_id = {r["run_id"]: r for r in client.get("/api/runs").json()}
    q8, q4 = by_id[ids["perf_q8"]], by_id[ids["perf_q4"]]
    assert q8["energy_measured"] is True and q8["metrics"]["perf.joules_per_output_token"] > 0
    assert q4["energy_measured"] is False and "perf.joules_per_output_token" not in q4["metrics"]
    base = by_id[ids["eval_base"]]
    assert base["energy_measured"] is False and "eval.joules_per_successful_task" not in base["metrics"]


def test_models_carry_lineage_and_their_evidence(seeded):
    client, ids, _ = seeded
    models = {m["model_id"]: m for m in client.get("/api/models").json()}
    assert models[ids["base"]]["kind"] == "base" and models[ids["base"]]["parent"] is None
    assert models[ids["adapter"]]["parent"] == ids["base"] and models[ids["adapter"]]["parent_name"] == "base-fixture-model"
    q8 = models[ids["quant_Q8_0"]]
    assert q8["kind"] == "quantised" and q8["parent"] == ids["adapter"] and q8["quant"]["method"] == "Q8_0" and q8["quant"]["gguf_bytes"] > 0
    assert [e["run_id"] for e in q8["evaluations"]] == [ids["eval_q8"]] and [p["run_id"] for p in q8["performance"]] == [ids["perf_q8"]]
    assert set(q8["evaluations"][0]["eval"]["rates"]) == set(record.SCORERS)


def test_evaluation_detail_is_the_contract(seeded):
    client, ids, _ = seeded
    ev = client.get(f"/api/evaluations/{ids['eval_finetuned']}").json()
    assert ev["schema_version"] == 1 and len(ev["samples"]) == 12 and ev["model"]["lineage_kind"] == "finetuned"
    assert sum(ev["failure_counts"].values()) == 12 and ev["annotations"] == []
    # A run that is not an evaluation has no contract; say so rather than 500.
    assert client.get(f"/api/evaluations/{ids['train_run']}").status_code == 400


def test_compare_pairs_two_evaluations(seeded):
    client, ids, _ = seeded
    c = client.get("/api/compare", params={"a": ids["eval_base"], "b": ids["eval_finetuned"]}).json()
    assert c["aligned_samples"] == 12 and c["scorers"]["task_completion"]["n"] == 9
    assert c["scorers"]["task_completion"]["diff_b_minus_a"] > 0 and "mcnemar_p" in c["scorers"]["task_completion"]


def test_adjudication_through_the_api_matches_the_cli_rules(seeded):
    client, _, tmp = seeded
    names = {s["name"]: s for s in client.get("/api/evalsets").json()}
    assert names["fixture-set"]["status"]["n_pending"] == 12 and names["fixture-set"]["status"]["meta_adjudicated"] is False
    doc = client.get("/api/evalsets/fixture-set").json()
    ids_ = [c["id"] for c in doc["cases"]]
    assert any(f["check"] == "coverage" for f in doc["findings"])

    r = client.post("/api/evalsets/fixture-set/finalise", json={"reviewer": "t"})
    assert r.status_code == 409  # nothing reviewed yet
    body = {"reviewer": "t", "verdicts": [{"id": ids_[0], "verdict": "reject", "note": "stale"},
                                          {"id": ids_[1], "verdict": "edit", "input": "Edited question?"},
                                          *({"id": i, "verdict": "accept"} for i in ids_[2:])]}
    st = client.post("/api/evalsets/fixture-set/verdicts", json=body).json()
    assert st["n_cases"] == 11 and st["n_rejected"] == 1 and st["n_edited"] == 1 and st["complete"] is True
    assert client.post("/api/evalsets/fixture-set/finalise", json={"reviewer": "t"}).json()["meta_adjudicated"] is True
    on_disk = {c.id: c for c in C.load_cases(tmp / "evalsets" / "fixture-set")}
    assert on_disk[ids_[1]].input == "Edited question?" and ids_[0] not in on_disk
    assert C.read_meta(tmp / "evalsets" / "fixture-set")["adjudicated"] is True


def test_writes_refuse_bad_input(seeded):
    client, _, tmp = seeded
    assert client.post("/api/evalsets/fixture-set/verdicts", json={"reviewer": "t", "verdicts": [{"id": "no-such", "verdict": "accept"}]}).status_code == 404
    assert client.post("/api/evalsets/fixture-set/verdicts", json={"reviewer": "", "verdicts": [{"id": "x", "verdict": "accept"}]}).status_code == 422
    assert client.post("/api/evalsets/fixture-set/verdicts", json={"reviewer": "t", "verdicts": [{"id": "x", "verdict": "approve"}]}).status_code == 422
    # A set name is one path component; nothing outside the sets directory is addressable.
    (tmp / "outside").mkdir(exist_ok=True)
    (tmp / "outside" / "cases.jsonl").write_text("")
    for name in ("..%2Foutside", "%2E%2E", ".hidden", "a%2Fb"):
        assert client.get(f"/api/evalsets/{name}").status_code in (400, 404), name
    assert client.get("/api/nothing").status_code == 404


def test_annotation_through_the_api(seeded):
    client, ids, _ = seeded
    run_id = ids["eval_base"]
    sid = next(x["sample_id"] for x in client.get(f"/api/evaluations/{run_id}").json()["samples"] if x["failure"] != "none")
    r = client.post(f"/api/evaluations/{run_id}/annotations", json={"sample_id": sid, "judgement": "agree", "reviewer": "r"})
    assert r.status_code == 200 and r.json()["judgement"] == "agree"
    assert client.post(f"/api/evaluations/{run_id}/annotations", json={"sample_id": "nope", "judgement": "agree", "reviewer": "r"}).status_code == 404
    assert len(client.get(f"/api/evaluations/{run_id}").json()["annotations"]) == 1


def test_surface_refuses_a_public_bind_unless_asked():
    from quollity.surface import serve

    assert serve._is_loopback("127.0.0.1") and serve._is_loopback("::1") and serve._is_loopback("localhost")
    with pytest.raises(SystemExit, match="no authentication"):
        serve.serve(host="0.0.0.0", port=0, evalsets_dir=None, allow_remote=False)
