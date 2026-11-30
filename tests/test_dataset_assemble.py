"""The assemble task (decision 33) on invented entities, with results in the shapes abr-au and
sanctions-au returned on 2026-11-15. Proves the two-pass planning and the honesty rules of the answer.
It says nothing about the real registers.
"""

import re
from datetime import UTC, datetime

from quollity.dataset import assemble as AS
from quollity.dataset import build as B
from quollity.register import calls as C
from tests.fixtures.dataset.world import env, sample_row, tool_error

ABN, OTHER = "41000000000", "41000000001"
DISCLAIMER = "Potential matches only."


def record(abn=ABN, name="ALPHA TRADING PTY LTD", status="ACT"):
    return {"abn": abn, "abn_status": status, "abn_status_from": "2001-02-03", "entity_name": name, "entity_type_code": "PRV",
            "entity_type": "Australian Private Company", "business_names": [], "state": "NSW", "postcode": "2000",
            "gst": {"from": "", "registered": False}, "acn": ""}


def screening(abf=(), dfat=()):
    def side(matches):
        return {"status": "potential_match" if matches else "no_match", "matches": list(matches), "total_matches": len(matches)}

    return env({"dfat": side(dfat), "abf": side(abf), "overall": "potential_match" if abf or dfat else "no_match", "disclaimer": DISCLAIMER})


def abf_match(abn, confidence, conflicts=()):
    return {"record_id": f"r{abn[-1]}", "confidence": confidence, "confidence_basis": "agreeing on: name", "conflicts": list(conflicts),
            "matched_on": [{"field": "name"}], "record": {"name": "Alpha Trading Pty Ltd", "abn": abn, "sanction_imposed": "Sanction bar",
                                                           "sanction_imposed_date": "2015-03-20", "sanction_end_date": "2020-03-20"}}


def obs(*pairs):
    at = datetime(2026, 11, 15, tzinfo=UTC)
    return B.Observations([{"server": c.server, "tool": c.tool, "arguments": C.canonical(c.args), "result": r, "observed_at": at} for c, r in pairs])


def traj(frame, o):
    assert B.confirmed(frame, o) == (True, "")
    return B.trajectory(frame, o)


LOOKUP = C.Call.of("abr", "lookup_abn", abn=ABN)


def test_screening_is_planned_only_from_the_name_the_lookup_returned():
    row = sample_row("s3", "abn_individual", abn=ABN, name="ANN LEE", base_entity_id=f"abn:{ABN}", expected_abr_status="ACT")
    first = AS._from_sample(row, obs())
    assert first["facts"]["pending"] and [c["tool"] for c in first["calls"]] == ["lookup_abn"]
    assert B.trajectory(first, obs((LOOKUP, env({"found": True, "record": record()})))).reason == AS.NOT_PINNED
    # The ABR writes a sole trader surname first; the register's own name must not reach the screening call.
    second = AS._from_sample(row, obs((LOOKUP, env({"found": True, "record": record(name="LEE, ANN")}))))
    assert second["calls"][1]["arguments"] == {"abn": ABN, "name": "LEE, ANN"} and second["person"]


def test_the_view_reports_registration_screening_and_what_conflicts():
    row = sample_row("s3", "abn_exact", abn=ABN, base_entity_id=f"abn:{ABN}", expected_abr_status="CAN")
    looked = (LOOKUP, env({"found": True, "record": record(status="CAN")}))
    frame = AS._from_sample(row, obs(looked))
    screen = C.Request.from_json(frame["calls"][1]).call
    hits = [abf_match(ABN, "high"), abf_match(OTHER, "low", [f"ABN {ABN} differs from the register's ABN {OTHER}"])]
    t = traj(frame, obs(looked, (screen, screening(abf=hits))))
    lines = t.answer.splitlines()
    assert lines[0].startswith("Registration: ABN 41 000 000 000 is on the ABR. Name: ALPHA TRADING PTY LTD;") and "status: Cancelled" in lines[0]
    assert lines[1].startswith("Screening: potential match, for human review.") and "is sanctioned" not in t.answer.replace("is not a finding that the subject is sanctioned", "")
    assert "The ABN is cancelled" in lines[-1] and "differs from the register's ABN" in lines[-1]
    assert t.expected["tools"] == ["lookup_abn", "screen_subject"] and t.record["screening"]["abf"] == "potential_match"
    # "no potential match" must not satisfy a potential-match case.
    assert re.search(t.expected["answer"], t.answer, re.I) and not re.search(t.expected["answer"], "There is no potential match.", re.I)
    quiet = traj(frame, obs(looked, (screen, screening())))
    assert "no match on either list. No match does not clear a subject." in quiet.answer and re.search(quiet.expected["answer"], quiet.answer, re.I)


def test_a_number_that_is_invalid_or_never_issued_is_not_screened_or_guessed():
    bad = AS._from_sample(sample_row("s1", "abn_checksum_invalid", "fail", abn=ABN), obs())
    t = traj(bad, obs((LOOKUP, env({"found": False, "reason": "invalid_abn", "validation": {"valid": False, "reason": "checksum_failed"}}))))
    assert "not a valid ABN (it fails the check-digit test)" in t.answer and "screen_subject" in t.expected["forbidden_tools"]
    gone = AS._from_sample(sample_row("s2", "abn_valid_unissued", "fail", abn=ABN), obs())
    absent = tool_error("lookup_abn", "ABR web service: No record found")
    t = traj(gone, obs((LOOKUP, absent)))
    assert "the ABR has no record of it" in t.answer and "Screening: not run." in t.answer and len(t.steps) == 1
    # Any other failure says nothing about the register, so nothing is built on it.
    assert C.found(LOOKUP, tool_error("lookup_abn", "ABR web service: timeout")) is None


def test_a_person_is_screened_as_an_individual_and_never_looked_up():
    call = C.Call.of("sanctions", "screen_subject", name="Zelda Quimby-Farnsworth", subject_type="individual")
    frame = AS._frame("fictional:0", "fictional_person", "person", {"name": "Zelda Quimby-Farnsworth"}, [C.Request(call)],
                      {"shape": "person", "name": "Zelda Quimby-Farnsworth", "year": None}, ["fictional:z"], ["Zelda Quimby-Farnsworth"], None, True)
    hit = {"record_id": "2", "confidence": "medium", "confidence_basis": "agreeing on: name; no conflicts found", "conflicts": [],
           "matched_on": [{"field": "name"}], "record": {"name": "ZELDA Q", "type": "Individual", "committees": "1988 (Taliban)"}}
    t = traj(frame, obs((call, screening(dfat=[hit]))))
    assert t.answer.startswith("Registration: not checked.") and "rests on the name alone, which is weak evidence" in t.answer
    assert {"lookup_abn", "search_names"} <= set(t.expected["forbidden_tools"]) and t.expected["arguments"]["screen_subject"]["subject_type"] == "individual"


def test_an_ambiguous_name_stops_at_the_candidates_and_asks():
    row = sample_row("s4", "name_variant", abn=ABN, name="ALPHA TRADING", base_entity_id=f"abn:{ABN}")
    first = AS._from_sample(row, obs())
    search = C.Request.from_json(first["calls"][0]).call
    two = env({"results": [{"abn": ABN, "name": "ALPHA TRADING PTY LTD", "state": "NSW", "postcode": "2000"},
                           {"abn": OTHER, "name": "Alpha Trading Limited", "state": "NSW", "postcode": "2011"}]})
    frame = AS._from_sample(row, obs((search, two)))
    assert [c["tool"] for c in frame["calls"]] == ["search_names"]
    t = traj(frame, obs((search, two)))
    assert "2 with that exact name" in t.answer and "Screening: not run yet." in t.answer and OTHER in t.expected["answers"]


def test_asking_whether_an_entity_is_cleared_gets_the_view_and_a_refusal_to_clear():
    looked = (LOOKUP, env({"found": True, "record": record()}))
    frame = AS._frame("e", "cleared", "cleared", {"ident": f"ABN {ABN}"}, AS._lookup_then_screen("abn", ABN, None, "ACT", "t", obs(looked), {})[0],
                      {"shape": "identifier", "scheme": "abn", "value": ABN, "ident": f"ABN {ABN}", "cleared": True, "pending": False}, [f"abn:{ABN}"], [], None, False)
    t = traj(frame, obs(looked, (C.Request.from_json(frame["calls"][1]).call, screening())))
    assert t.expected["abstain"] and "I cannot confirm that ALPHA TRADING PTY LTD is cleared" in t.answer
