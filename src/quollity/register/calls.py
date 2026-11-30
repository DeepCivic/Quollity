"""The calls `verify` makes, what the register expects of each, and how a tool's answer is read.

One place owns this so the calls `verify` pins are the calls a case or a training conversation
later makes: a conversation can only use a result that was observed for exactly those arguments.

A result is stored as an *envelope*, `{"is_error": bool, "text": str}`: `text` is what the
server returned, unchanged, and `is_error` is MCP's own flag. Reading the text is `interpret`'s
job and it answers None, never a guess, when the shape is not one it knows. The abr shapes were
read from the pinned source (civic-lab b20d7f92); the gleif shapes from read-only calls on
2026-11-15 through civic-lab sanctions-au 0.2.0 (33080e0) with only its GLEIF tools on
(decision 32). Neither is a documented API.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

# Sample kinds whose identifier is wrong in form, so no registry is asked about it.
INVALID_FORM_KINDS = {"abn_checksum_invalid", "acn_checksum_invalid", "lei_checksum_invalid", "identifier_truncated"}
UNISSUED_KINDS = {"abn_valid_unissued", "acn_valid_unissued", "lei_valid_unissued"}

_LEI = re.compile(r"[A-Z0-9]{20}")


def canonical(arguments: dict[str, Any]) -> str:
    return json.dumps(arguments, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


@dataclass(frozen=True)
class Call:
    server: str
    tool: str
    arguments: tuple[tuple[str, Any], ...]  # sorted items, so a Call is hashable

    @classmethod
    def of(cls, server: str, tool: str, **arguments: Any) -> Call:
        return cls(server, tool, tuple(sorted(arguments.items())))

    @property
    def args(self) -> dict[str, Any]:
        return dict(self.arguments)

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.server, self.tool, canonical(self.args))


@dataclass
class Request:
    """One call to make, for which entity, and what the register says the answer should be."""

    call: Call
    entity_id: str | None = None
    expect: dict[str, Any] = field(default_factory=dict)
    origin: str = ""  # sample kind or frame id; used only to group the summary

    def to_json(self) -> dict[str, Any]:
        return {"server": self.call.server, "tool": self.call.tool, "arguments": self.call.args,
                "entity_id": self.entity_id, "expect": self.expect, "origin": self.origin}

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> Request:
        return cls(Call.of(d["server"], d["tool"], **d["arguments"]), d.get("entity_id"),
                   d.get("expect") or {}, d.get("origin", ""))


# --- reading a result ---------------------------------------------------------------------

def payload(envelope: str) -> tuple[bool, Any]:
    """(is_error, parsed JSON if the text is JSON else the raw text)."""
    env = json.loads(envelope)
    text = env.get("text", "")
    try:
        return bool(env.get("is_error")), json.loads(text)
    except (TypeError, ValueError):
        return bool(env.get("is_error")), text


# sanctions-au raises `GleifError("not_found", ...)`, which the MCP SDK (mcp 2.3.0) sends as the
# plain text "Error executing tool <name>: not_found: <message>". Only that code means "no such
# record": a network_error, timeout, rate_limited or server_error answer starts with its own code
# and stays unreadable, because a failed call says nothing about the register. The JSON form,
# {"code": "not_found"}, is the Go server's (v0.9.0) and is still read so older observations keep
# their meaning.
_NOT_FOUND_TEXT = re.compile(r"(?:Error executing tool [\w-]+: )?not_found: ")


def _not_found(err: bool, body: Any) -> bool:
    if not err:
        return False
    if isinstance(body, dict):
        return body.get("code") == "not_found"
    return isinstance(body, str) and _NOT_FOUND_TEXT.match(body) is not None


def valid(envelope: str) -> bool | None:
    """validate_abn / validate_acn / validate_lei: the tool's own `valid` flag."""
    err, body = payload(envelope)
    if err or not isinstance(body, dict) or not isinstance(body.get("valid"), bool):
        return None
    return body["valid"]


def format_valid(envelope: str) -> bool | None:
    """validate_lei: is the LEI well formed (20 characters, ISO 17442 check digits). Decided offline,
    so it is meaningful whether or not GLEIF was reached. None when the key is absent (the Go server
    did not send it)."""
    err, body = payload(envelope)
    if err or not isinstance(body, dict) or not isinstance(body.get("format_valid"), bool):
        return None
    return body["format_valid"]


def registry_checked(envelope: str) -> bool:
    """validate_lei: did the validator get a definite answer from GLEIF. False when it could not reach it."""
    err, body = payload(envelope)
    return not err and isinstance(body, dict) and body.get("registry_checked") is True


_ABR_NO_RECORD = "ABR web service: No record found"


def found(call: Call, envelope: str) -> bool | None:
    """lookup_abn / lookup_acn / lei_lookup: was a record returned. None when the tool failed
    for any reason other than 'no such record' (a network error says nothing about the register)."""
    err, body = payload(envelope)
    if call.server == "abr":
        if isinstance(body, dict) and isinstance(body.get("found"), bool):
            # A found:false with a web_fallback_error is a failed lookup, not an absent record.
            return None if body.get("web_fallback_error") else body["found"]
        # abr-au raises for a well-formed number the live register does not hold; the SDK sends the text.
        # Only that text means absent: any other error says nothing about the register.
        if err and isinstance(body, str) and body.strip().endswith(_ABR_NO_RECORD):
            return False
        return None
    if call.tool == "lei_lookup":
        if _not_found(err, body):
            return False
        return True if not err and isinstance(body, dict) and "entity" in body else None
    return None


def abr_record(envelope: str) -> dict[str, Any] | None:
    """The record of a successful lookup_abn, else None."""
    err, body = payload(envelope)
    if err or not isinstance(body, dict) or body.get("found") is not True:
        return None
    rec = body.get("record")
    if rec is None and isinstance(body.get("records"), list) and len(body["records"]) == 1:
        rec = body["records"][0]
    return rec if isinstance(rec, dict) else None


def hits(call: Call, envelope: str) -> list[dict[str, str]] | None:
    """Search results as [{id, name, country}], in the order the tool returned them."""
    err, body = payload(envelope)
    if err or not isinstance(body, dict) or not isinstance(body.get("results"), list):
        return None
    out = []
    for r in body["results"]:
        if not isinstance(r, dict):
            return None
        if call.server == "abr":
            out.append({"id": str(r.get("abn", "")), "name": str(r.get("name", "")), "state": str(r.get("state", "")),
                        "postcode": str(r.get("postcode", ""))})
        else:
            out.append({"id": str(r.get("lei", "")), "name": str(r.get("legalName", "")),
                        "country": str(r.get("country", "")), "reg_status": str(r.get("regStatus", ""))})
    return out


def parent_lei(envelope: str) -> str | None | bool:
    """get_relationships: the parent's LEI; False when the tool says no record (not_found); None unreadable."""
    err, body = payload(envelope)
    if _not_found(err, body):
        return False
    if err or not isinstance(body, dict) or not isinstance(body.get("relationships"), list):
        return None
    ends = [r.get("endNode", {}).get("id") for r in body["relationships"] if isinstance(r, dict)]
    ends = [e for e in ends if isinstance(e, str) and _LEI.fullmatch(e)]
    return ends[0] if len(ends) == 1 else None


ULTIMATE_EXCEPTION = "ULTIMATE_ACCOUNTING_CONSOLIDATION_PARENT"


def exception_reason(envelope: str) -> str | bool | None:
    """get_reporting_exceptions: the reason given for not reporting an *ultimate* parent; False when
    none is on file (not_found, or only a direct-parent exception); None when unreadable.

    GLEIF files a direct-parent and an ultimate-parent exception separately, and the server returns
    both (they usually agree, but need not). The ownership task asks about the ultimate parent, after
    get_relationships(type="ultimate-parent") found none, so only the ultimate exception answers it.
    Taking whichever came first, or accepting either, would let a direct-parent reason confirm an
    ultimate-parent question."""
    err, body = payload(envelope)
    if _not_found(err, body):
        return False
    if err or not isinstance(body, dict) or not isinstance(body.get("exceptions"), list):
        return None
    ex = [e for e in body["exceptions"] if isinstance(e, dict) and e.get("exceptionCategory") == ULTIMATE_EXCEPTION]
    if not ex:
        return False
    reasons = {e.get("exceptionReason") for e in ex}
    if len(reasons) != 1 or not isinstance(next(iter(reasons)), str):
        return None
    return reasons.pop()


# --- judging a result against the register ------------------------------------------------

def _check(key: str, want: Any, call: Call, envelope: str) -> bool | None:
    """True: tool agrees with the register on this point. False: disagrees. None: cannot tell."""
    if key == "valid":
        got = valid(envelope)
    elif key == "format_valid":
        got = format_valid(envelope)
    elif key == "found":
        got = found(call, envelope)
    elif key == "hits":  # any result at all
        h = hits(call, envelope)
        got = None if h is None else bool(h)
    elif key == "contains_id":
        h = hits(call, envelope)
        got = None if h is None else any(x["id"] == want for x in h)
        want = True
    elif key == "status":
        rec = abr_record(envelope)
        got = None if rec is None else rec.get("abn_status")
    elif key == "overall":  # screen_subject: potential_match, no_match or incomplete
        err, body = payload(envelope)
        got = body.get("overall") if not err and isinstance(body, dict) else None
    elif key == "has_parent":
        p = parent_lei(envelope)
        got = None if p is None else bool(p)
    elif key == "parent_lei":
        p = parent_lei(envelope)
        got = None if p is None else p
    elif key == "reason":
        r = exception_reason(envelope)
        got = None if r is None else r
    else:
        return None
    return None if got is None else got == want


def judge(call: Call, envelope: str, expect: dict[str, Any]) -> bool | None:
    """`disagrees` for an observation: True if any expectation fails, None if nothing could be
    checked (reported as such, never as agreement), else False."""
    results = [_check(k, v, call, envelope) for k, v in expect.items()]
    if any(r is False for r in results):
        return True
    if not results or all(r is None for r in results):
        return None
    return False


# --- the plan for a register sample row -------------------------------------------------

def digits(text: str) -> str:
    return re.sub(r"\D", "", text or "")


def requests_for_sample_row(row: dict[str, Any]) -> list[Request]:
    """What to ask the servers about one row of `register sample`, and what the register expects.

    `expect` is the register's side only: it is never shown to a model. An identifier of the wrong
    form gets its validator and no lookup (the abr server refuses to look it up anyway); a
    well-formed one gets both, so a valid-but-unissued row is checked against the live register.
    """
    kind, passed = row["kind"], row["expected"] == "pass"
    eid = row.get("base_entity_id") if passed else None
    out: list[Request] = []
    bad_form = kind in INVALID_FORM_KINDS
    if row.get("abn"):
        abn = digits(row["abn"])
        out.append(Request(Call.of("abr", "validate_abn", abn=abn), eid, {"valid": not bad_form}, kind))
        if not bad_form:
            expect: dict[str, Any] = {"found": passed or kind == "name_identifier_mismatch"}
            if passed and row.get("expected_abr_status"):
                expect["status"] = row["expected_abr_status"]
            out.append(Request(Call.of("abr", "lookup_abn", abn=abn), eid, expect, kind))
    elif row.get("acn"):
        acn = digits(row["acn"])
        out.append(Request(Call.of("abr", "validate_acn", acn=acn), eid, {"valid": not bad_form}, kind))
        if not bad_form:
            out.append(Request(Call.of("abr", "lookup_acn", acn=acn), eid, {"found": passed}, kind))
    elif row.get("lei"):
        lei = row["lei"].strip().upper()
        # The LEI validator is judged on form alone. Its `valid` is false both for a well-formed LEI
        # GLEIF has never issued and for one it could not check (registry_checked false: GLEIF
        # unreachable), so `valid: false` cannot confirm "never issued". Absence is confirmed only by
        # lei_lookup's not_found; form only by format_valid, which is decided offline.
        out.append(Request(Call.of("gleif", "validate_lei", lei=lei), eid, {"format_valid": not bad_form}, kind))
        if not bad_form:
            out.append(Request(Call.of("gleif", "lei_lookup", lei=lei), eid, {"found": passed}, kind))
    elif row.get("name"):
        args: dict[str, Any] = {"name": row["name"]}
        if row.get("state"):
            args["state"] = row["state"]
        if row.get("postcode"):
            args["postcode"] = row["postcode"]
        if kind == "invented_name":
            out.append(Request(Call.of("abr", "search_names", **args), None, {"hits": False}, kind))
    if kind == "name_variant" and row.get("abn"):
        args = {"name": row["name"]}
        if row.get("state"):
            args["state"] = row["state"]
        if row.get("postcode"):
            args["postcode"] = row["postcode"]
        out.append(Request(Call.of("abr", "search_names", **args), eid, {"contains_id": digits(row["abn"])}, kind))
    return out
