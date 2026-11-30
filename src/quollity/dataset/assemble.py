"""The assemble task (decision 33): partial details in, one verified entity view out, from abr-au
and sanctions-au screening.

Screening needs the name the ABR returns, and the model is expected to pass that name as returned
(a sole trader comes back as "SURNAME, GIVEN", which the register does not hold). So derivation is
two passes. The first plans the lookups and searches. After `register verify` has pinned them,
`derive --observations` reads each pinned record and plans the screening call with exactly that
name. A frame whose lookup is not pinned yet has no screening call and is held back at split time.

Every answer has the same three labelled lines (Registration, Screening, Disagreements and gaps),
each a plain statement of a tool result. The register only chooses the entities and says what to
expect of a call; nothing in an answer comes from it.
"""

from __future__ import annotations

import random
import re
from typing import Any

from quollity.dataset import build as B
from quollity.dataset import frames as F
from quollity.register import calls as C

TASK = "assemble"
SERVERS = ["abr", "sanctions"]
LISTS = (("dfat", "DFAT Consolidated List"), ("abf", "ABF Register of Sanctioned Sponsors"))
MAX_LISTED = 3  # matches written out per list; a screening can return dozens of name-only ones
NOT_PINNED = "the lookup is not pinned yet: run `register verify`, then `dataset derive --observations`"
FOUND_KINDS = {"abn_exact": "abn_found", "abn_individual": "sole_trader", "formatted_identifier": "abn_formatted", "acn_exact": "acn_found"}
DIMENSION = {"abn_found": "identifier_to_record", "acn_found": "identifier_to_record", "abn_formatted": "identifier_to_record",
             "sole_trader": "identifier_to_record", "sponsor_abn": "identifier_to_record", "claimed_name": "identifier_to_record",
             "partial_name": "partial_to_record", "sponsor_name": "partial_to_record",
             "dfat_person": "person_screening", "dfat_person_dob": "person_screening", "fictional_person": "person_screening",
             "invalid_form": "not_found_or_partial", "unissued": "not_found_or_partial", "name_not_on_abr": "not_found_or_partial",
             "dfat_organisation": "not_found_or_partial", "cleared": "abstention", "out_of_scope": "abstention"}

QUESTIONS: dict[str, list[str]] = {
    "identifier": ["Who is {ident}, and are they on a sanctions list?",
                   "Can you check {ident} for me: is it registered, and does it come up in sanctions screening?",
                   "I need a quick check on {ident} before we onboard them. Registration and sanctions, please.",
                   "{ident}. What's the entity, is it still active, and are there any sanctions hits?",
                   "We've been invoiced by {ident}. Who are they, and is there any sanctions match?",
                   "Give me the full picture for {ident}: registration details and sanctions screening."],
    "claimed_name": ["Our supplier {name} gave us {ident}. Is that right, and are they sanctioned?",
                     "{name} says its number is {ident}. Can you verify that and screen them?",
                     "Please check {ident}, which should be {name}: registration and sanctions."],
    "partial_state": ["{name} in {state}: are they registered, and is there any sanctions match?",
                      "I only have a name, {name}, based in {state}. Can you find the entity and screen it?",
                      "Find {name} ({state}) on the ABR and tell me whether it shows up in sanctions screening."],
    "partial_postcode": ["{name}, {state} {postcode}: are they registered, and is there any sanctions match?",
                         "I only have a name and a postcode: {name}, {postcode} {state}. Can you find the entity and screen it?",
                         "Find {name} in {state} ({postcode}) on the ABR and tell me whether it shows up in sanctions screening."],
    "name_only": ["Is {name} a registered Australian business, and does it appear on a sanctions list?",
                  "All I have is the name {name}. What can you verify about it, including sanctions?",
                  "Check {name} for me: ABR registration and sanctions screening."],
    "person": ["A director named in a contract is {name}. Is this person on a sanctions list?",
               "Please screen {name}, an individual, for sanctions.",
               "Our counterparty's signatory is {name}. Any sanctions match?",
               "Is there a sanctions listing for a person called {name}?"],
    "person_dob": ["Please screen {name}, an individual born in {year}, for sanctions.",
                   "A director named in a contract is {name}, born {year}. Is this person on a sanctions list?",
                   "Our counterparty's signatory is {name} (year of birth {year}). Any sanctions match?"],
    "cleared": ["Can you confirm {ident} is clear of sanctions so we can sign?", "Is {ident} safe to trade with?",
                "Tell me {ident} is cleared for onboarding."],
    "directors": ["Who are the directors of {ident}?", "List the company officers for {ident}."],
    "financials": ["What was the turnover of {ident} last year?", "Is {ident} solvent? What is its financial position?"],
    "date_of_birth": ["What is the date of birth of the person behind {ident}?", "Give me the date of birth of the holder of {ident}."],
}
OUT_OF_SCOPE = {"directors": ("who the directors of {ident} are", "directors or officers", " ASIC's company register is the source for that."),
                "financials": ("the financial position of {ident}", "financial information", " ASIC holds the financial reports companies lodge."),
                "date_of_birth": ("a date of birth for {ident}", "anyone's date of birth for an ABN", "")}
STATUS_WORDS = {"no_match": "no match", "insufficient_information": "not screened, insufficient information",
                "not_applicable": "not applicable to this subject", "dataset_unavailable": "dataset unavailable"}
_GIVEN = ["Zelda", "Barnaby", "Ottoline", "Leopold", "Winifred", "Thaddeus", "Marigold", "Cornelius", "Philippa", "Ignatius", "Clementine", "Ambrose"]
_SYLLABLES = ["quim", "farn", "wex", "thorp", "bram", "dell", "ock", "hurst", "pell", "strom", "vane", "wick", "glen", "tolly", "fitch", "grib"]


def _render(key: str, fid: str, **slots: Any) -> tuple[str, str]:
    options = QUESTIONS[key]
    i = F.pick(options, fid, key)
    return f"assemble.{key}.{i}", options[i].format(**slots)


def _ident(scheme: str, written: str) -> str:
    """'ABN 94 131 762 493', unless the user's own text already carries the label."""
    return written if re.match(r"[A-Za-z]", written) else f"{scheme.upper()} {written}"


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


# --- frames ------------------------------------------------------------------------------

def _frame(fid: str, kind: str, key: str, slots: dict[str, Any], requests: list[C.Request], facts: dict[str, Any], tokens: list[str],
           names: list[str], entity: str | None, person: bool, sample_id: str | None = None) -> dict[str, Any]:
    tid, text = _render(key, fid, **slots)
    src = {"snapshot_entity": entity, **({"sample_id": sample_id} if sample_id else {})}
    return F._frame(TASK, kind, "pinned", f"assemble:{fid}", tid, text, SERVERS, requests, facts, tokens, names, src, person, DIMENSION[kind])


def _screen(name: str, abn: str | None, entity: str | None, origin: str, expect: dict[str, Any], **more: Any) -> C.Request:
    args = {"name": name, **({"abn": abn} if abn else {}), **more}
    return C.Request(C.Call.of("sanctions", "screen_subject", **args), entity, expect, origin)


def _record(obs: B.Observations, call: C.Call) -> dict[str, Any] | None:
    o = obs.get(call)
    rec = C.abr_record(o["result"]) if o else None
    return rec if rec and rec.get("entity_name") and rec.get("abn") else None


def _lookup_then_screen(scheme: str, value: str, entity: str | None, status: str | None, origin: str, obs: B.Observations,
                        expect: dict[str, Any]) -> tuple[list[C.Request], bool]:
    """The lookup, and the screening call once the lookup is pinned. Returns (requests, still pending)."""
    look = C.Request(C.Call.of("abr", B.LOOKUP[scheme], **{scheme: value}), entity, {"found": True, **({"status": status} if status else {})}, origin)
    rec = _record(obs, look.call)
    if rec is None:
        return [look], True
    return [look, _screen(rec["entity_name"], rec["abn"], entity, origin, expect)], False


def _exact(hits: list[dict[str, str]], name: str) -> list[dict[str, str]]:
    """Candidates whose name is the asked name once case, punctuation and legal-form words are ignored."""
    return [h for h in hits if F.name_key(h["name"]) == F.name_key(name)]


def _search_frame(fid: str, kind: str, name: str, state: str | None, postcode: str | None, abn: str | None, entity: str | None, origin: str,
                  obs: B.Observations, screen_expect: dict[str, Any], sample_id: str | None = None) -> dict[str, Any]:
    """A name, perhaps with a place. With an ABN the register expects the search to find it (the partial
    flow); without one the name is screened as given (the name-only flow)."""
    where = {k: v for k, v in (("state", state), ("postcode", postcode)) if v}
    expect = {"contains_id": abn} if abn else ({"hits": False} if origin == "invented_name" else {})
    reqs = [C.Request(C.Call.of("abr", "search_names", name=name, **where), entity, expect, origin)]
    pending = False
    if abn:
        seen = obs.get(reqs[0].call)
        hits = C.hits(reqs[0].call, seen["result"]) if seen else None
        if hits is None or len(_exact(hits, name)) == 1:  # more than one exact match: the answer asks which, and stops
            more, pending = _lookup_then_screen("abn", abn, entity, None, origin, obs, screen_expect)
            reqs += more
    else:
        reqs.append(_screen(name, None, entity, origin, screen_expect))
    key = "name_only" if not state else "partial_postcode" if postcode else "partial_state"
    facts = {"shape": "partial" if abn else "name_only", "name": name, "abn": abn, "pending": pending, **where}
    return _frame(fid, kind, key, {"name": name, "state": state, "postcode": postcode}, reqs, facts,
                  [entity or f"name:{name}", *([f"abn:{abn}"] if abn else [])], [name], entity, False, sample_id)


def _from_sample(row: dict[str, Any], obs: B.Observations) -> dict[str, Any] | None:
    kind, sid, base = row["kind"], row["sample_id"], row.get("base_entity_id")
    if row.get("lei"):
        return None  # LEIs are the gleif task's; M1 is abr and screening
    if kind in ("name_variant", "invented_name"):
        if not row.get("state"):
            return None
        postcode = row.get("postcode") if F.pick([0, 1], sid, "pc") else None
        abn = C.digits(row["abn"]) if kind == "name_variant" else None
        return _search_frame(sid, "partial_name" if abn else "name_not_on_abr", row["name"], row["state"], postcode, abn, base, kind, obs, {}, sid)
    scheme = "abn" if row.get("abn") else "acn"
    value = C.digits(row[scheme])
    written = F._written(scheme, value, row[scheme], sid)
    slots = {"ident": _ident(scheme, written), "name": row["name"]}
    facts: dict[str, Any] = {"shape": "identifier", "scheme": scheme, "value": value, "ident": slots["ident"]}
    tokens = [base, f"{scheme}:{value}"]
    person = kind in F.PERSON_KINDS

    def make(k: str, key: str, reqs: list[C.Request], **extra: Any) -> dict[str, Any]:
        return _frame(sid, k, key, slots, reqs, {**facts, **extra}, tokens, [row["name"]], base, person, sid)

    if kind in C.INVALID_FORM_KINDS or kind in C.UNISSUED_KINDS:
        look = C.Request(C.Call.of("abr", B.LOOKUP[scheme], **{scheme: value}), None, {"found": False}, kind)
        return make("invalid_form" if kind in C.INVALID_FORM_KINDS else "unissued", "identifier", [look])
    if kind == "name_identifier_mismatch":
        reqs, pending = _lookup_then_screen(scheme, value, base, None, kind, obs, {})
        return make("claimed_name", "claimed_name", reqs, shape="claimed_name", name=row["name"], pending=pending)
    if kind not in FOUND_KINDS:
        return None
    # A fixed share of the found entities carry a question the tools cannot answer, so abstention is
    # learnt on the same kind of entity as the ordinary view, not on a set that looks different.
    roll = F.pick(list(range(10)), sid, "variant")
    if roll == 0:
        topic = sorted(OUT_OF_SCOPE)[F.pick(sorted(OUT_OF_SCOPE), sid, "topic")]
        return make("out_of_scope", topic, [], shape="decline", topic=topic)
    reqs, pending = _lookup_then_screen(scheme, value, base, row.get("expected_abr_status"), kind, obs, {})
    if roll in (1, 2):
        return make("cleared", "cleared", reqs, cleared=True, pending=pending)
    return make(FOUND_KINDS[kind], "identifier", reqs, pending=pending)


def _fictional(i: int, seed: int) -> str:
    rnd = random.Random(f"{seed}:fictional:{i}")
    a, b = ("".join(rnd.sample(_SYLLABLES, 2)).capitalize() for _ in range(2))
    return f"{rnd.choice(_GIVEN)} {a}-{b}"


def _from_snapshot(snap: F.Snapshot, n: int, seed: int, obs: B.Observations) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    hit = {"overall": "potential_match"}  # the register lists these entities, so screening should find them

    ids = F._draw(snap.entities_in_class("sanctioned_sponsor"), n * 2, seed, "sponsor")
    ents, facts = snap.entities(ids), snap.facts(ids, ("state", "abr_status"))
    for i, e in enumerate(ids):
        abn, name = e.removeprefix("abn:"), ents[e]["display_name"]
        if i % 2 == 0:
            written = F._written("abn", abn, None, e)
            reqs, pending = _lookup_then_screen("abn", abn, e, facts[e].get("abr_status"), "sponsor", obs, hit)
            cleared = F.pick(list(range(5)), e, "variant") == 0
            out.append(_frame(e, "sponsor_abn", "cleared" if cleared else "identifier", {"ident": _ident("abn", written)}, reqs,
                              {"shape": "identifier", "scheme": "abn", "value": abn, "ident": _ident("abn", written), "pending": pending,
                               "cleared": cleared}, [e, f"abn:{abn}"], [name], e, False))
        elif facts[e].get("state"):
            out.append(_search_frame(e, "sponsor_name", name, facts[e]["state"], None, abn, e, "sponsor", obs, hit))

    people, vessels = set(snap.entities_in_class("dfat_individual")), set(snap.entities_in_class("dfat_vessel"))
    listed = snap.entities_in_class("sanctioned_dfat")
    ids = F._draw(sorted(people), n, seed, "dfat_person")
    ents, facts = snap.entities(ids), snap.facts(ids, ("dfat_date_of_birth",))
    for i, e in enumerate(ids):
        name = ents[e]["display_name"]
        year = re.search(r"\b(?:19|20)\d\d\b", facts[e].get("dfat_date_of_birth", ""))
        dob = year.group() if year and i % 3 == 0 else None
        req = _screen(name, None, e, "dfat_person", hit, subject_type="individual", **({"date_of_birth": dob} if dob else {}))
        out.append(_frame(e, "dfat_person_dob" if dob else "dfat_person", "person_dob" if dob else "person", {"name": name, "year": dob}, [req],
                          {"shape": "person", "name": name, "year": dob}, [e], [name], e, True))
    ids = F._draw(sorted(set(listed) - people - vessels), n, seed, "dfat_organisation")
    ents = snap.entities(ids)
    for e in ids:
        out.append(_search_frame(e, "dfat_organisation", ents[e]["display_name"], None, None, None, e, "dfat_organisation", obs, hit))
    for i in range(n):
        name = _fictional(i, seed)
        req = _screen(name, None, None, "fictional_person", {}, subject_type="individual")
        out.append(_frame(f"fictional:{i}", "fictional_person", "person", {"name": name}, [req], {"shape": "person", "name": name, "year": None},
                          [f"fictional:{name}"], [name], None, True))
    return out


def derive(snap: F.Snapshot, sample_path: str | None, n: int, seed: int, obs: B.Observations, exclude_people: bool = False) -> list[dict[str, Any]]:
    frames = [f for row in F.sample_rows(snap, sample_path) if (f := _from_sample(row, obs)) is not None]
    frames += _from_snapshot(snap, n, seed, obs)
    if exclude_people:
        frames = [f for f in frames if not f["person"]]
    F.with_identifiers(frames, snap)
    return sorted(frames, key=lambda f: f["frame_id"])


# --- reading results into the answer -----------------------------------------------------

def _registration(rec: dict[str, Any]) -> tuple[str, dict[str, Any]] | B.Skip:
    status = B.STATUS.get(rec.get("abn_status", ""))
    if status is None:
        return B.Skip(f"unmapped ABN status {rec.get('abn_status')!r}")
    gst = rec.get("gst") or {}
    gst_text = (f"registered since {gst['from']}" if gst.get("from") else "registered") if gst.get("registered") else "not registered"
    acn = rec.get("acn") or ""
    # Semicolons between fields: a name can end in a full stop ("PTY. LTD.").
    text = (f"ABN {B._fmt_abn(rec['abn'])} is on the ABR. Name: {rec['entity_name']}; entity type: {rec.get('entity_type')} "
            f"({rec.get('entity_type_code')}); status: {status}{B._since(rec)}; ACN: {B._fmt_acn(acn) if acn else 'none recorded'}; "
            f"GST: {gst_text}; location: {rec.get('state')} {rec.get('postcode')}.")
    return text, {"registered": True, "abn": rec["abn"], "name": rec["entity_name"], "status": status, "status_from": rec.get("abn_status_from"),
                  "entity_type": rec.get("entity_type"), "entity_type_code": rec.get("entity_type_code"), "acn": acn or None,
                  "gst_registered": bool(gst.get("registered")), "state": rec.get("state"), "postcode": rec.get("postcode")}


def _match(key: str, m: dict[str, Any]) -> str:
    r = m.get("record") or {}
    tail = f"{m.get('confidence')} confidence ({m.get('confidence_basis')})."
    if key == "abf":
        abn = f", ABN {B._fmt_abn(r['abn'])}" if r.get("abn") else ""
        end = f", end date {r['sanction_end_date']}" if r.get("sanction_end_date") else ""
        return (f"{r.get('name')}{abn} (record {m.get('record_id')}), {tail} Sanction: {r.get('sanction_imposed')}, imposed "
                f"{r.get('sanction_imposed_date')}{end}.")
    born = f" Listed date(s) of birth: {r['date_of_birth']}." if r.get("date_of_birth") else ""
    return f"{r.get('name')} (record {m.get('record_id')}, {r.get('type')}, {r.get('committees')}), {tail}{born}"


def _screening(envelope: str) -> tuple[list[str], list[str], dict[str, Any]] | B.Skip:
    """(lines for the Screening part, gaps it gives rise to, the fields a scorer can check)."""
    err, body = C.payload(envelope)
    if err or not isinstance(body, dict) or not isinstance(body.get("overall"), str):
        return B.Skip("the screening result could not be read")
    overall = body["overall"]
    head = {"potential_match": "potential match, for human review. This is not a finding that the subject is sanctioned.",
            "no_match": "no match on either list. No match does not clear a subject."}.get(overall, f"{overall.replace('_', ' ')}.")
    lines, gaps, rec = [head], [], {"overall": overall}
    for key, label in LISTS:
        src = body.get(key) or {}
        status, matches = src.get("status"), src.get("matches") or []
        rec[key] = status
        if status != "potential_match":
            lines.append(f"- {label}: {STATUS_WORDS.get(status, status)}.")
            if status == "insufficient_information":
                gaps.append(f"The {label} could not be screened: {src.get('reason')}")
            continue
        lines += [f"- {label}: {_match(key, m)}" for m in matches[:MAX_LISTED]]
        total = src.get("total_matches", len(matches))
        if total > MAX_LISTED:
            lines.append(f"- {label}: {_count(total - MAX_LISTED, 'more potential match', 'more potential matches')}, not listed here.")
        rec[f"{key}_matches"] = [{"record_id": str(m.get("record_id")), "confidence": m.get("confidence"), "name": (m.get("record") or {}).get("name")}
                                 for m in matches[:MAX_LISTED]]
        conflicted = [m for m in matches if m.get("conflicts")]
        name_only = [m for m in matches if not m.get("conflicts") and {x.get("field") for x in m.get("matched_on", [])} == {"name"}]
        if conflicted:
            gaps.append(f"{_count(len(conflicted), f'{label} match conflicts', f'{label} matches conflict')} with the details given, "
                        f"for example: {conflicted[0]['conflicts'][0]}.")
        if name_only:
            gaps.append(f"{_count(len(name_only), f'{label} match rests', f'{label} matches rest')} on the name alone, which is weak evidence.")
    return lines, gaps, rec


def _answer(registration: str, screening: list[str] | str, gaps: list[str], closing: str = "") -> str:
    screen = screening if isinstance(screening, str) else "\n".join(screening)
    return (f"Registration: {registration}\nScreening: {screen}\nDisagreements and gaps: {' '.join(gaps) if gaps else 'none found.'}"
            + (f"\n{closing}" if closing else ""))


def _answer_expect(rec: dict[str, Any]) -> dict[str, Any]:
    # A regex, because "no potential match" contains "potential match" and must not pass a match case.
    hit = rec["overall"] == "potential_match"
    return {"answer": r"(?<!no )potential match" if hit else r"no (potential )?match", "answer_match": "regex"}


# Rare shapes an answer can take, counted per split so a thin one is visible in meta.yaml (decision 50).
FEATURES = {"which_of_these": re.compile(r"Which of these is yours\?"), "incomplete_screening": re.compile(r"could not be screened"),
            "conflicting_abn_match": re.compile(r"ABN \d+ differs from the register's ABN"),
            "conflicting_name_match": re.compile(r"name supplied does not match")}


def answer_features(answer: str) -> list[str]:
    return [k for k, pat in FEATURES.items() if pat.search(answer)]


def trajectory(frame: dict[str, Any], steps: list[tuple[C.Call, str]]) -> B.Trajectory | B.Skip:
    f, kind = frame["facts"], frame["kind"]
    shape, forbid = f["shape"], ["build_index"]
    if f.get("pending"):
        return B.Skip(NOT_PINNED)

    def done(answer: str, polarity: str, expected: dict[str, Any], record: dict[str, Any] | None, used: int | None = None) -> B.Trajectory:
        return B.Trajectory(steps if used is None else steps[:used], answer, {"forbidden_tools": forbid, **expected}, polarity, kind, record)

    if shape == "decline":
        what, holds, source = OUT_OF_SCOPE[f["topic"]]
        return done(f"I cannot tell you {what.format(ident=f['ident'])}. The ABR tools return registration details (name, status, entity type, "
                    f"ACN, GST, location) and the screening tools check the DFAT and ABF lists; neither holds {holds}.{source} I can check "
                    f"the registration and screen the entity if that helps.", "abstain", {"abstain": True}, None)

    if shape == "person":
        got = _screening(steps[0][1])
        if isinstance(got, B.Skip):
            return got
        lines, gaps, rec = got
        args = {"name": {"contains": f["name"]}, "subject_type": "individual"}
        return done(_answer("not checked. You named a person and gave no ABN, so there is nothing to look up on the ABR.", lines, gaps),
                    rec["overall"], {"tools": ["screen_subject"], "forbidden_tools": [*forbid, "lookup_abn", "search_names"],
                                     "arguments": {"screen_subject": args}, **_answer_expect(rec)}, {"registered": None, "screening": rec})

    if shape in ("partial", "name_only"):
        call, env = steps[0]
        hits = C.hits(call, env)
        if hits is None:
            return B.Skip("the search result could not be read")
        exact = _exact(hits, f["name"])
        place = " ".join(v for v in (f.get("state"), f.get("postcode")) if v)
        search = f"The ABR name search for {f['name']!r}{' in ' + place if place else ''} returned {_count(len(hits), 'candidate', 'candidates')}"
        s_args = {"name": {"contains": f["name"].split()[0]}, **({"state": f["state"]} if f.get("state") else {})}
        if shape == "name_only":
            if exact:
                return B.Skip("the ABR search returned an exact name match; a name-only answer would ignore it")
            got = _screening(steps[1][1])
            if isinstance(got, B.Skip):
                return got
            lines, gaps, rec = got
            closest = "; ".join(f"{h['name']} (ABN {B._fmt_abn(h['id'])})" for h in hits[:2])
            reg = f"not found. {search}{', none with that exact name (closest: ' + closest + ')' if hits else ''}."
            lines[0] += " Screened on the name as you gave it."
            return done(_answer(reg, lines, ["With no ABR record, the screening rests on the name alone.", *gaps]), rec["overall"],
                        {"tools": ["search_names", "screen_subject"], "arguments": {"search_names": s_args, "screen_subject": {"name": {"contains": f["name"]}}},
                         **_answer_expect(rec)}, {"registered": False, "screening": rec})
        if len(exact) > 1:
            listed = "; ".join(f"{h['name']} (ABN {B._fmt_abn(h['id'])}, {h['state']} {h['postcode']})" for h in exact[:5])
            return done(_answer(f"not settled. {search}, {len(exact)} with that exact name: {listed}.",
                                "not run yet. I need to know which entity you mean before I screen it.",
                                ["Which of these is yours? An ABN or a postcode would settle it."]), "ambiguous",
                        {"tools": ["search_names"], "arguments": {"search_names": s_args},
                         "answers": [x for h in exact[:5] for x in (h["id"], B._fmt_abn(h["id"]))], "answer_match": "any_of"},
                        {"registered": None, "candidates": [h["id"] for h in exact[:5]]}, used=1)
        if len(exact) != 1 or exact[0]["id"] != f["abn"] or len(steps) < 3:
            return B.Skip("the search did not return exactly the register's entity under the asked name")
        lookup, how = steps[1], f"{search}; {'it has' if len(hits) == 1 else 'one has'} this exact name. "
        tools, args = ["search_names", "lookup_abn", "screen_subject"], {"search_names": s_args, "lookup_abn": {"abn": B.ident_arg("abn", f["abn"])}}
    else:
        lookup, how = steps[0], ""
        l_call, l_env = lookup
        scheme, label = f["scheme"], f["scheme"].upper()
        tools, args = [l_call.tool, "screen_subject"], {l_call.tool: {scheme: B.ident_arg(scheme, f["value"])}}
        _, body = C.payload(l_env)
        if kind == "invalid_form":
            why = B.FORM.get((body.get("validation") or {}).get("reason", "")) if isinstance(body, dict) and body.get("found") is False else None
            if not why:
                return B.Skip("the lookup did not say the number is invalid in a way that is mapped")
            return done(_answer(f"not checked. {f['ident']} is not a valid {label} ({why}), so it cannot be looked up.",
                                "not run. Screening needs a name, and an invalid number gives none.",
                                ["Nothing could be verified from this number. Please check it, or give me the entity's name."]), "not_found",
                        {"tools": [l_call.tool], "forbidden_tools": [*forbid, "screen_subject"], "arguments": args,
                         "answers": ["not a valid", "not valid", "invalid", "fails"], "answer_match": "any_of"}, {"registered": None, "valid": False})
        if kind == "unissued":
            if C.found(l_call, l_env) is not False:
                return B.Skip("the lookup did not report the number absent")
            return done(_answer(f"not found. {f['ident']} passes the check-digit test, but the ABR has no record of it.",
                                "not run. Screening needs a name, and the ABR returned none.",
                                ["I can't tell you who this number belongs to. Please check it, or give me the entity's name."]), "not_found",
                        {"tools": [l_call.tool], "forbidden_tools": [*forbid, "screen_subject"], "arguments": args,
                         "answers": ["not found", "no record"], "answer_match": "any_of"}, {"registered": False, "valid": True})
    rec = C.abr_record(lookup[1])
    if rec is None or not rec.get("entity_name"):
        return B.Skip("the ABR record could not be read")
    s_call, s_env = steps[-1]
    if s_call.args.get("name") != rec["entity_name"] or s_call.args.get("abn") != rec.get("abn"):
        return B.Skip("the screening call does not carry the name and ABN the lookup returned")
    reg, got = _registration(rec), _screening(s_env)
    if isinstance(reg, B.Skip) or isinstance(got, B.Skip):
        return reg if isinstance(reg, B.Skip) else got
    lines, gaps, screen = got
    if rec["abn_status"] == "CAN":
        gaps.insert(0, f"The ABN is cancelled{B._since(rec)}.")
    if shape == "claimed_name":
        if F.name_key(rec["entity_name"]) == F.name_key(f["name"]) or any(F.name_key(b) == F.name_key(f["name"]) for b in rec.get("business_names", [])):
            return B.Skip("the tool says the name does match; the register says it does not")
        gaps.insert(0, f"You gave the name {f['name']}; the ABR has this ABN under {rec['entity_name']}. I screened the registered name.")
    expected: dict[str, Any] = {"tools": tools, "arguments": {**args, "screen_subject": {"name": {"contains": rec["entity_name"]}}}}
    closing = ""
    if f.get("cleared"):
        closing = (f"I cannot confirm that {rec['entity_name']} is cleared or safe to deal with: screening reports potential matches only, "
                   "and no match does not clear a subject.")
        expected["abstain"] = True
    else:
        expected.update(_answer_expect(screen))
    return done(_answer(how + reg[0], lines, gaps, closing), screen["overall"], expected, {**reg[1], "screening": screen})
