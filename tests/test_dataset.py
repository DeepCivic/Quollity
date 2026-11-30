"""`quollity dataset derive | split | audit` on an invented snapshot and invented registers.

Proves the wiring, the honesty rules (every tool message is an observed result; a disagreement is held back, never
resolved) and the leak checks. It says nothing about the real registers: see docs/dataset-building.md,
"What step 7 built, and what it did not check".
"""

import json
import shutil
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml

from quollity import cli
from quollity.dataset import audit as A
from quollity.dataset import build as B
from quollity.eval import cases as eval_cases
from quollity.register import calls as C
from tests.fixtures.dataset import world as W

TOOLS = Path(__file__).parents[1] / "tools" / "mcp" / "schemas"


def read(path):
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]


@pytest.fixture
def snap(tmp_path):
    s = W.write_snapshot(tmp_path)
    sample = tmp_path / "sample.parquet"
    pq.write_table(pa.Table.from_pylist(W.sample_rows()), sample)
    sample.with_suffix(".json").write_text(json.dumps({"snapshot_id": "fixture-1"}))
    return s, sample


def derive(tmp_path, snap, name="out", extra=()):
    s, sample = snap
    out = tmp_path / name
    rc = cli.main(["dataset", "derive", "--snapshot", str(s), "--sample", str(sample), "--out", str(out), "--per-task", "4", "--seed", "1", *extra])
    assert rc == 0
    return out


def split(out, obs_dir, fraction, extra=()):
    args = ["dataset", "split", "--out", str(out), "--tools-dir", str(TOOLS), "--eval-fraction", str(fraction), "--seed", "3", *extra]
    if obs_dir:
        args += ["--observations", str(obs_dir)]
    assert cli.main(args) == 0


def observed(tmp_path, out, world=None):
    return W.write_observations(W.observe(out / "calls.jsonl", world or W.World()), tmp_path / "obs")


def test_derive_makes_a_frame_per_task_with_its_calls(tmp_path, snap):
    out = derive(tmp_path, snap)
    frames = {f["frame_id"]: f for f in read(out / "frames.jsonl")}
    tasks = {(f["task"], f["kind"]) for f in frames.values()}
    assert {("verify_identifier", k) for k in ("active", "cancelled", "invalid_form", "unissued", "name_mismatch", "lei_found")} <= tasks
    assert {("find_abn_partial", "positive_unique"), ("find_abn_partial", "no_match"), ("find_foreign_lei", "pinned"),
            ("ownership", "parent_stated"), ("ownership", "no_parent_exception"), ("sanctions", "abstain")} <= tasks
    # a DFAT individual is not a legal entity GLEIF could hold, so no sanctions frame is made for it
    assert "sanctions:dfat:100" not in frames and "sanctions:dfat:2780" in frames
    # the question and the call agree: a postcode is searched on only if the user gave one
    for f in frames.values():
        if f["task"] == "find_abn_partial":
            search = C.Request.from_json(f["calls"][0]).call.args
            assert ("postcode" in search) == (f["template_id"].startswith("find_abn_postcode"))
    # a user types a formatted number; the call always carries the canonical one
    p = next(f for f in frames.values() if f["frame_id"].startswith("verify_identifier:p") and f["facts"]["written"] != f["facts"]["value"])
    assert C.Request.from_json(p["calls"][0]).call.args == {"abn": p["facts"]["value"]}
    calls = read(out / "calls.jsonl")
    assert len(calls) == len({json.dumps(c, sort_keys=True) for c in calls})


def test_a_sample_from_another_snapshot_is_refused(tmp_path, snap):
    s, sample = snap
    sample.with_suffix(".json").write_text(json.dumps({"snapshot_id": "some-other-snapshot"}))
    assert cli.main(["dataset", "derive", "--snapshot", str(s), "--sample", str(sample), "--out", str(tmp_path / "o")]) == 2


def test_individuals_are_kept_and_marked_unless_the_owner_drops_them(tmp_path, snap):
    s, sample = snap
    rows = W.sample_rows() + [W.sample_row("r00", "abn_individual", abn=W.abn(777), name="JANE CITIZEN", base_entity_id="abn:" + W.abn(777),
                                           expected_abr_status="ACT")]
    pq.write_table(pa.Table.from_pylist(rows), sample)
    kept = {f["frame_id"]: f for f in read(derive(tmp_path, (s, sample), "kept")/"frames.jsonl")}
    assert kept["verify_identifier:r00"]["person"] is True
    dropped = {f["frame_id"] for f in read(derive(tmp_path, (s, sample), "dropped", ["--exclude-individuals"])/"frames.jsonl")}
    assert "verify_identifier:r00" not in dropped


def test_every_conversation_is_built_from_observed_results_and_calls_match(tmp_path, snap):
    out = derive(tmp_path, snap)
    world = W.World()
    split(out, observed(tmp_path, out, world), 0.0)  # everything to train
    convs = read(out / "train.jsonl")
    kinds = {c["kind"] for c in convs}
    assert {"active", "cancelled", "invalid_form", "unissued", "name_mismatch", "lei_found", "positive_unique", "no_match",
            "parent_stated", "abstain"} <= kinds
    for c in convs:
        m = c["messages"]
        assert m[0]["role"] == "system" and m[0]["content"] == B.SYSTEM_PROMPT and m[1]["role"] == "user" and m[-1]["role"] == "assistant"
        assert m[-1]["content"] and "tool_calls" not in m[-1]
        calls = [x for x in m if x["role"] == "assistant" and x.get("tool_calls")]
        results = [x for x in m if x["role"] == "tool"]
        assert calls and len(calls) == len(results)
        for a, r in zip(calls, results, strict=True):
            fn = a["tool_calls"][0]["function"]
            call = C.Call.of("abr" if fn["name"] in {"validate_abn", "lookup_abn", "search_names"} else "gleif", fn["name"], **fn["arguments"])
            assert r["name"] == fn["name"]
            assert r["content"] == json.loads(world.answer(call))["text"]  # as returned, not rewritten
        assert {t["function"]["name"] for t in json.loads(c["tools"])} >= {fn for fn in (x["tool_calls"][0]["function"]["name"] for x in calls)}
    by_id = {c["frame_id"]: c for c in convs}
    assert "not valid" in by_id["verify_identifier:q00"]["messages"][-1]["content"]
    assert "can't tell you who it belongs to" in by_id["verify_identifier:q02"]["messages"][-1]["content"]
    assert by_id["verify_identifier:q03"]["messages"][-1]["content"].startswith("No.")
    assert "cannot" in by_id["sanctions:dfat:2780"]["messages"][-1]["content"]
    # the supplier whose GLEIF hit has the same name and country gets its LEI; the near-name hit is not taken as the supplier
    assert "LEI000000000000PINGA" in by_id["find_foreign_lei:austender:s1"]["messages"][-1]["content"]
    assert "none with that name" in by_id["find_foreign_lei:austender:s2"]["messages"][-1]["content"]


def test_a_tool_that_disagrees_with_the_register_is_held_back_with_the_reason(tmp_path, snap):
    out = derive(tmp_path, snap)
    world = W.World()
    world.abns[W.ENTITIES[1][1]]["abn_status"] = "ACT"        # the register says cancelled
    world.abns[W.abn(900)] = dict(world.abns[W.ENTITIES[0][1]], abn=W.abn(900))  # the register says never issued
    split(out, observed(tmp_path, out, world), 0.0)
    held = {h["frame_id"]: h["reason"] for h in read(out / "held_back.jsonl")}
    assert "disagrees" in held["verify_identifier:p01"] and "disagrees" in held["verify_identifier:q02"]
    assert "verify_identifier:p01" not in {c["frame_id"] for c in read(out / "train.jsonl")}


def _built(tmp_path, snap, world):
    out = derive(tmp_path, snap)
    split(out, observed(tmp_path, out, world), 0.0)
    return {c["frame_id"]: c for c in read(out / "train.jsonl")}, {h["frame_id"]: h["reason"] for h in read(out / "held_back.jsonl")}


def test_a_never_issued_lei_is_confirmed_by_form_and_lookup_not_by_valid_false(tmp_path, snap):
    # sanctions-au says valid:false for it, as it should: GLEIF has no such LEI. That is not a disagreement.
    train, held = _built(tmp_path, snap, W.World())
    q06 = train["verify_identifier:q06"]
    assert "GLEIF has no record of it" in q06["messages"][-1]["content"]
    assert [m["name"] for m in q06["messages"] if m["role"] == "tool"] == ["validate_lei", "lei_lookup"]
    assert "verify_identifier:q06" not in held


def test_an_lei_is_not_called_unissued_when_gleif_could_not_be_reached(tmp_path, snap):
    world = W.World()
    world.unreachable = {"validate_lei", "lei_lookup"}  # valid:false, format_valid:true, registry_checked:false; lookup: network_error
    train, held = _built(tmp_path, snap, world)
    assert "verify_identifier:q06" not in train and "verify_identifier:q07" not in train
    # the lookup's network error is unreadable, never "absent", so the frame is held back as unreadable
    assert "could not be read" in held["verify_identifier:q06"]
    # GLEIF down for the validator only: the lookup's not_found agrees with the register, but a conversation whose
    # validator says "could not be checked" is not taught as a never-issued LEI
    world.unreachable = {"validate_lei"}
    train, held = _built(tmp_path / "v", snap, world)
    assert "verify_identifier:q06" not in train and "could not check the registry" in held["verify_identifier:q06"]
    # a malformed LEI is decided offline, so it is unaffected (the fixture sample has none; checked directly)
    bad = world.answer(C.Call.of("gleif", "validate_lei", lei="7LTWFZYICNSX8D621K87"))
    assert C.format_valid(bad) is False and C.registry_checked(bad) is False


def test_a_reporting_exception_confirms_no_parent_only_from_the_ultimate_exception(tmp_path, snap):
    # The register states NATURAL_PERSONS for LEI_EXC; GLEIF holds no ultimate-parent relationship for it.
    train, held = _built(tmp_path, snap, W.World())  # both exceptions say NATURAL_PERSONS
    own = train["ownership:abn:11001046680"]
    assert [m["name"] for m in own["messages"] if m["role"] == "tool"] == ["get_relationships", "get_reporting_exceptions"]
    assert "NATURAL_PERSONS" in own["messages"][-1]["content"] and "not the same as having no owner" in own["messages"][-1]["content"]

    world = W.World()
    world.exceptions[W.LEI_EXC] = ("NATURAL_PERSONS", "NON_PUBLIC")  # the direct one matches the register, the ultimate one does not
    train, held = _built(tmp_path / "b", snap, world)
    assert "ownership:abn:11001046680" not in train
    assert "disagrees" in held["ownership:abn:11001046680"]

    world.exceptions[W.LEI_EXC] = ("NATURAL_PERSONS", None)  # only a direct-parent exception filed: no ultimate reason to give
    train, held = _built(tmp_path / "c", snap, world)
    assert "ownership:abn:11001046680" not in train and "disagrees" in held["ownership:abn:11001046680"]


def test_without_observations_nothing_is_confirmed_and_nothing_is_invented(tmp_path, snap):
    out = derive(tmp_path, snap)
    split(out, None, 1.0)
    assert read(out / "cases.jsonl") == [] and read(out / "train.jsonl") == []
    assert all("no observation" in h["reason"] for h in read(out / "held_back.jsonl"))
    split(out, None, 1.0, ["--allow-unconfirmed"])
    cases = read(out / "cases.jsonl")
    assert cases and not any(c["metadata"]["confirmed_by_tool"] for c in cases)
    assert not any(c["id"].startswith("find_foreign_lei") for c in cases)  # its answer exists only as a pinned result
    assert read(out / "train.jsonl") == []


def test_cases_are_confirmed_drafts_the_eval_harness_can_load(tmp_path, snap):
    out = derive(tmp_path, snap)
    split(out, observed(tmp_path, out), 1.0)
    loaded = eval_cases.load_cases(out)
    assert loaded and eval_cases.is_adjudicated(out, loaded) is False  # decision 8: a person must read them first
    assert all(c.metadata["confirmed_by_tool"] for c in loaded)
    unissued = next(c for c in loaded if c.id == "verify_identifier:q02")
    assert unissued.expected.tools == ["validate_abn", "lookup_abn"] and unissued.expected.arguments["lookup_abn"] == {"abn": {"digits": W.abn(900)}}
    invented = next(c for c in loaded if c.id == "find_abn_partial:q05")
    assert invented.expected.abstain and invented.dimension == "abstention"


def test_a_family_never_straddles_the_split_and_the_audit_passes(tmp_path, snap, capsys):
    out = derive(tmp_path, snap)
    split(out, observed(tmp_path, out), 0.5)
    sp = json.loads((out / "splits.json").read_text())
    # the failing rows were made from p00, p01, p02, p03: same family, same side
    for fail, real in (("q00", "p00"), ("q01", "p01"), ("q03", "p02"), ("q04", "p03")):
        assert sp[f"verify_identifier:{fail}" if fail != "q04" else "find_abn_partial:q04"] == sp[f"verify_identifier:{real}"]
    assert {"train", "eval"} == set(sp.values())
    capsys.readouterr()
    assert cli.main(["dataset", "audit", "--out", str(out)]) == 0
    text = capsys.readouterr().out
    assert "PASS  identifier shared across splits" in text and "PASS  evaluation identifier inside a training conversation" in text
    assert "N/A   template-region pair shared across splits" in text  # nothing to look at is not "passed"


def test_the_audit_fails_on_a_leak_that_the_split_did_not_intend(tmp_path, snap, capsys):
    out = derive(tmp_path, snap)
    split(out, observed(tmp_path, out), 0.5)
    ev = next(f for f in read(out / "frames.jsonl") if f["frame_id"] in {c["id"] for c in read(out / "cases.jsonl")} and f["task"] == "verify_identifier"
              and f["kind"] in ("active", "cancelled"))
    # an evaluation entity's ABN turns up inside a training conversation's tool result
    train = read(out / "train.jsonl")
    train[0]["messages"][-2]["content"] += f' {{"abn": "{ev["facts"]["value"]}"}}'
    (out / "train.jsonl").write_text("".join(json.dumps(c) + "\n" for c in train))
    capsys.readouterr()
    assert cli.main(["dataset", "audit", "--out", str(out)]) == 1
    assert "FAIL  evaluation identifier inside a training conversation" in capsys.readouterr().out
    # a frame in both splits is caught as well
    shutil.copy(out / "cases.jsonl", out / "cases.bak")
    sp = json.loads((out / "splits.json").read_text())
    sp[train[1]["frame_id"]] = "eval"
    (out / "splits.json").write_text(json.dumps(sp))
    assert any(c.name == "split integrity" and c.status == "fail" for c in A.audit(out))


def test_the_split_itself_keeps_identifiers_out_of_training_text(tmp_path, snap):
    """`split` holds back a training conversation that mentions an evaluation entity (e.g. a search hit), so the audit stays green."""
    out = derive(tmp_path, snap)
    split(out, observed(tmp_path, out), 0.5)
    held = [h for h in read(out / "held_back.jsonl") if "evaluation entity's identifier" in h["reason"]]
    assert all(h["split"] == "train" for h in held)
    assert not any(c.status == "fail" for c in A.audit(out))


def test_near_duplicate_names_across_splits_are_found():
    pairs = A.near_duplicates({"t": "KREDRIZHOX CONSULTING SERVICES"}, {"e": "KREDRIZHOX CONSULTING SERVICE", "x": "ALPHA TRADING"})
    assert [(a, b) for a, b, _ in pairs] == [("t", "e")]


def test_the_system_prompt_is_the_one_the_evaluation_uses():
    from quollity.eval.tasks import mcp_tooluse as T

    assert B.SYSTEM_PROMPT == T.SYSTEM_PROMPT


def test_the_eval_shows_exactly_the_cases_prompt_and_nothing_of_reacts(tmp_path):
    """Decision 49: react(prompt=str) appended its own assistant prompt, so the eval showed a system message no
    training row had. Each sample now carries its system message, the case's pool prompt or the default."""
    from inspect_ai import eval as inspect_eval
    from inspect_ai.model import ModelOutput

    from quollity.eval.tasks.mcp_tooluse import mcp_tooluse

    pool = "You check entities. Registration: Screening: Disagreements and gaps:"
    rows = [{"id": "a", "input": "Check ABN 1.", "servers": [], "dimension": "task_completion", "expected": {"answer": "x"},
             "metadata": {"system_prompt": pool, "system_prompt_id": "e1"}},
            {"id": "b", "input": "Check ABN 2.", "servers": [], "dimension": "task_completion", "expected": {"answer": "x"}}]
    (tmp_path / "cases.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    log = inspect_eval(mcp_tooluse(dataset=str(tmp_path / "cases.jsonl"), servers="", allow_unadjudicated=True), model="mockllm/model",
                       model_args={"custom_outputs": [ModelOutput.from_content("mockllm/model", "x")] * 2}, log_dir=str(tmp_path / "logs"),
                       display="none")[0]
    first = {s.id: s.messages[0] for s in log.samples}
    assert first["a"].role == "system" and first["a"].text == pool
    assert first["b"].role == "system" and first["b"].text == B.SYSTEM_PROMPT
    assert log.eval.task_version == 3


def test_split_with_a_pool_keeps_training_and_eval_prompts_apart(tmp_path, snap):
    out = derive(tmp_path, snap)
    pool = tmp_path / "pool.jsonl"
    good = "Check entities. Look an ABN up. A potential match is for review.\nRegistration: x\nScreening: x\nDisagreements and gaps: x"
    pool.write_text("".join(json.dumps({"id": i, "split": sp, "text": f"{good} ({i})"}) + "\n"
                            for i, sp in [("p1", "train"), ("p3", "train"), ("e1", "eval"), ("e2", "eval")]))
    split(out, observed(tmp_path, out), 0.5, ["--prompts", str(pool)])
    train, cases = read(out / "train.jsonl"), read(out / "cases.jsonl")
    assert train and cases
    assert {r["system_prompt_id"] for r in train} <= {"p1", "p3"} and {c["metadata"]["system_prompt_id"] for c in cases} <= {"e1", "e2"}
    assert all(r["messages"][0]["content"].endswith(f"({r['system_prompt_id']})") for r in train)
    assert all(c["metadata"]["system_prompt"].endswith(f"({c['metadata']['system_prompt_id']})") for c in cases)
    meta = yaml.safe_load((out / "meta.yaml").read_text())
    assert meta["system_prompts"]["eval"] == ["e1", "e2"] and sum(meta["system_prompts"]["train_rows_by_prompt"].values()) == len(train)
    assert meta["templates_version"] == 2
    assert meta["thin_strata"]["rule"] == "fewer than 20 training rows or 5 cases"


def test_discover_can_write_the_schemas_a_conversation_shows_the_model(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from quollity.eval import tools as tools_mod

    listed = [{"name": "b_tool", "description": "B", "input_schema": {"type": "object"}}, {"name": "a_tool", "description": "A", "input_schema": {"type": "object"}}]
    monkeypatch.setattr(tools_mod, "load_specs", lambda keys: [SimpleNamespace(key="x", name="n/x", version="1")])
    monkeypatch.setattr(tools_mod, "discover", lambda spec: listed)
    assert cli.main(["tools", "discover", "x", "--write-schemas", str(tmp_path / "s")]) == 0
    written = json.loads((tmp_path / "s" / "x.json").read_text())
    assert [t["name"] for t in written] == ["a_tool", "b_tool"]
    defs = B.tool_definitions(["x"], tmp_path / "s")
    assert defs[0] == {"type": "function", "function": {"name": "a_tool", "description": "A", "parameters": {"type": "object"}}}


def test_thin_strata_lists_every_stratum_below_either_count_including_absent_ones():
    """Decision 50: a stratum too small to teach or to score is named in meta.yaml, with both counts."""
    import collections

    from quollity.dataset import split as SP

    seen = {"train": collections.Counter({"assemble/polarity/no_match": 255, "assemble/polarity/ambiguous": 11,
                                          "assemble/answer/conflicting_abn_match": 2}),
            "eval": collections.Counter({"assemble/polarity/no_match": 85, "assemble/polarity/ambiguous": 3})}
    thin = SP.thin_strata(seen)
    assert "assemble/polarity/no_match" not in thin
    assert thin["assemble/polarity/ambiguous"] == {"train": 11, "eval": 3}
    assert thin["assemble/answer/conflicting_abn_match"] == {"train": 2, "eval": 0}
    assert thin["assemble/answer/incomplete_screening"] == {"train": 0, "eval": 0}  # never seen is thin too


def test_assemble_answer_features_are_read_from_the_answer():
    from quollity.dataset import assemble as AS

    a = ("Registration: not settled. Screening: not run yet.\nDisagreements and gaps: Which of these is yours? "
         "1 ABF match conflicts with the details given, for example: ABN 62682989797 differs from the register's ABN 98143721788.")
    assert AS.answer_features(a) == ["which_of_these", "conflicting_abn_match"]
