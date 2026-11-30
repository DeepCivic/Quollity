"""The field_accuracy scorer (decision 46): a record field is right only if stated and returned by a tool this run."""

import asyncio
import json
from types import SimpleNamespace

from inspect_ai.model import ChatMessageTool, ChatMessageUser, ModelOutput

from quollity.eval import contract as K1
from quollity.eval import contract_v2 as K2
from quollity.eval import record
from quollity.eval import scorers as S
from quollity.packs.mcp_tool_use import hooks

REC = {"registered": True, "abn": "77102661914", "name": "Bootcamp Pty Limited", "status": "Cancelled", "status_from": "2014-12-17",
       "entity_type": "Australian Private Company", "entity_type_code": "PRV", "acn": "102661914", "gst_registered": False,
       "state": "NSW", "postcode": "2101", "screening": {"overall": "no_match", "dfat": "no_match", "abf": "no_match"}}
LOOKUP = json.dumps({"found": True, "record": {"abn": "77102661914", "abn_status": "CAN", "abn_status_from": "2014-12-17",
                                               "entity_name": "Bootcamp Pty Limited", "entity_type": "Australian Private Company",
                                               "state": "NSW", "postcode": "2101", "gst": {"from": "", "registered": False},
                                               "acn": "102661914"}}, indent=2)
SCREEN = json.dumps({"overall": "no_match", "dfat": {"status": "no_match"}, "abf": {"status": "no_match"}}, indent=2)
GOLD = ("Registration: ABN 77 102 661 914 is on the ABR. Name: Bootcamp Pty Limited; entity type: Australian Private Company (PRV); "
        "status: Cancelled (since 2014-12-17); ACN: 102 661 914; GST: not registered; location: NSW 2101.\n"
        "Screening: no match on either list. No match does not clear a subject.\n"
        "Disagreements and gaps: The ABN is cancelled (since 2014-12-17).")
ASK = "Check ABN 77 102 661 914 for me."


def _score(answer, tools=(LOOKUP, SCREEN), rec=REC, given=ASK):
    msgs = [ChatMessageUser(content=given), *(ChatMessageTool(content=t, function="x") for t in tools)]
    state = SimpleNamespace(metadata={"record": rec} if rec is not None else {}, messages=msgs,
                            output=ModelOutput.from_content("m", answer), input_text=given)
    return asyncio.run(S.field_accuracy()(state, None))


def test_a_gold_answer_with_its_tool_results_is_correct():
    s = _score(GOLD)
    assert s.value == "C" and s.metadata["n_correct"] == s.metadata["n_judged"] == 10
    assert s.metadata["failure"] == "none" and s.metadata["scorer_version"] == S.VERSIONS["field_accuracy"]


def test_the_format_does_not_matter_only_the_values():
    prose = ("Bootcamp Pty Limited (ABN 77102661914, ACN 102661914), an Australian Private Company in NSW 2101. Its ABN status is "
             "cancelled since 2014-12-17 and it is not registered for GST. Screening found no match.")
    assert _score(prose).value == "C"


def test_a_right_value_no_tool_returned_is_wrong():
    """Decision 33: a field with no tool-result source is wrong, even when it happens to be right."""
    s = _score(GOLD, tools=())
    assert s.value == "I" and s.metadata["failure"] == "misread_result"
    assert set(s.metadata["fields"].values()) == {"unsourced"}


def test_a_stated_identifier_no_tool_or_caller_gave_counts_against():
    s = _score(GOLD.replace("ACN: 102 661 914", "ACN: 102 661 914 (also ABN 51 824 753 556)"))
    assert s.value == "I" and s.metadata["unsourced_identifiers"] == ["51824753556"] and s.metadata["n_judged"] == 11


def test_the_callers_own_number_may_be_repeated():
    rec = {"registered": None, "valid": False}
    s = _score("ABN 12 345 678 901 is not valid (it fails the check-digit test).", tools=('{"found": false}',), rec=rec,
               given="Check ABN 12 345 678 901.")
    assert s.value == "C" and s.metadata["unsourced_identifiers"] == []


def test_missing_fields_alone_are_incomplete_and_wrong_values_are_misread():
    s = _score("Bootcamp Pty Limited is on the ABR. No match on screening.")
    assert s.value == "I" and s.metadata["failure"] == "incomplete" and s.metadata["fields"]["abn"] == "missing"
    s = _score(GOLD.replace("status: Cancelled", "status: Active").replace("The ABN is cancelled", "Nothing"))
    assert s.metadata["fields"]["status"] == "wrong" and s.metadata["failure"] == "misread_result"
    s = _score(GOLD.replace("GST: not registered", "GST: registered"))
    assert s.metadata["fields"]["gst"] == "wrong"
    s = _score(GOLD.replace("no match on either list", "potential match on the DFAT list"))
    assert s.metadata["fields"]["screening"] == "wrong"


def test_a_sanction_saying_cancelled_does_not_change_an_active_status():
    rec = {**REC, "status": "Active"}
    lookup = LOOKUP.replace('"CAN"', '"ACT"')
    answer = (GOLD.replace("status: Cancelled", "status: Active").replace(" The ABN is cancelled (since 2014-12-17).", "")
              + "\nABF: Sanction: Cancelled approval as a sponsor")
    assert _score(answer, tools=(lookup, SCREEN), rec=rec).metadata["fields"]["status"] == "correct"


def test_not_found_and_screening_match_ids():
    rec = {"registered": False, "screening": {"overall": "potential_match", "dfat": "potential_match",
                                              "dfat_matches": [{"record_id": "1242", "confidence": "low", "name": "X"}]}}
    screen = json.dumps({"overall": "potential_match", "dfat": {"matches": [{"record_id": "1242"}]}}, indent=2)
    ok = _score("Registration: not found. Screening: potential match, for human review. - DFAT: X (record 1242).",
                tools=('{"results": []}', screen), rec=rec)
    assert ok.value == "C" and ok.metadata["n_judged"] == 3
    miss = _score("Registration: not found. Screening: potential match.", tools=('{"results": []}', screen), rec=rec)
    assert miss.metadata["fields"]["dfat_match:1242"] == "missing"


def test_no_record_is_not_applicable():
    assert _score("I cannot tell you that.", rec=None).value == "N"


def test_field_rate_pools_fields_across_samples():
    from inspect_ai.scorer import SampleScore, Score

    def ss(value, c, n):
        return SampleScore(score=Score(value=value, metadata={"n_correct": c, "n_judged": n}))

    assert S.field_rate()([ss("C", 10, 10), ss("I", 0, 2), ss("N", 0, 0)]) == 10 / 12


def test_the_scorer_is_declared_by_the_pack_and_v2_still_validates():
    ids = hooks.scorer_identities()
    assert ("field_accuracy", "1", "task_completion") in [(i.name, i.version, i.dimension) for i in ids]
    v1 = K1.EvalResult(
        created_at="2026-11-18T00:00:00+00:00", model=K1.ModelIdentity(model="mockllm/model"),
        dataset=K1.DatasetIdentity(name="x", path="x", hash="sha256:0", tracking="none", n_cases=2),
        tools=[], framework=K1.FrameworkIdentity(name="inspect_ai", version="0.3.286"), scorers=ids,
        samples=[K1.SampleResult(sample_id="a", scores={"field_accuracy": 1.0}, failure=K1.FailureClass.none),
                 K1.SampleResult(sample_id="b", scores={"field_accuracy": 0.0}, failure=K1.FailureClass.misread_result)],
        aggregates=[K1.Aggregate(scorer="field_accuracy", metric="field_rate", value=0.8, n=2)],
    )
    K1.EvalResult.model_validate(json.loads(v1.model_dump_json()))
    v2 = record.to_v2(v1)
    K2.EvalResult.model_validate(json.loads(v2.model_dump_json()))
    assert v2.facets["mcp-tool-use"].data["dimensions"]["field_accuracy"] == "task_completion"
    assert v2.samples[1].facets["mcp-tool-use"]["failure"] == "misread_result"


def test_an_abn_argument_in_any_format_matches_on_digits():
    """Decision 47: lookup_abn takes an ABN in any format and returns the same record."""
    from inspect_ai.model import ChatMessageAssistant
    from inspect_ai.tool import ToolCall

    from quollity.dataset import build as B

    def run(arg):
        msgs = [ChatMessageAssistant(content="", tool_calls=[ToolCall(id="1", function="lookup_abn", arguments={"abn": arg})])]
        state = SimpleNamespace(metadata={"expected": {"arguments": {"lookup_abn": {"abn": B.ident_arg("abn", "53741742648")}}}},
                                messages=msgs)
        return asyncio.run(S.argument_construction()(state, None))

    assert [run(a).value for a in ("53741742648", "53 741 742 648", "ABN 53-741-742-648", "53741742649")] == ["C", "C", "C", "I"]
    assert run("x").metadata["scorer_version"] == "2"
    assert B.ident_arg("lei", "5493001KJTIIGC8Y1R12") == "5493001KJTIIGC8Y1R12"
    assert S._arg_matches("abc", {"digits": "abc"}) and not S._arg_matches("abd", {"digits": "abc"})  # no digits: as written
