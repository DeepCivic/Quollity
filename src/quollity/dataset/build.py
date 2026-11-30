"""From a frame and the pinned tool results to an evaluation case and a training conversation.

Two rules keep a conversation honest:

1. Every tool message is a result `verify` observed for exactly those arguments, unchanged. Nothing
   is written by hand and nothing is replayed from a different call.
2. The final answer is built from what that result says, and a frame is *skipped*, with the reason
   kept, when the result and the register disagree (a status that changed, a parent the tool does
   not return, a name that is the same after all). A conversation never picks a side.

The answer templates are plain statements of the result. They do not add knowledge: the model is
taught to read a tool answer, not to recall a register.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from quollity.dataset.frames import name_key
from quollity.register import calls as C

# The default system prompt, identical to eval/tasks/mcp_tooluse.py's (a test keeps them equal). A set built with
# `split --prompts` gives each row a prompt from a pool instead (decision 48), and each case records the one the
# evaluation must show; the eval shows exactly that text (decision 49).
SYSTEM_PROMPT = """You answer questions using the tools available to you. Call a tool only
when it is needed for the question; do not call tools the question does not require. If the
tools cannot answer the question, or you lack the information to use them correctly, say
that you cannot complete the request rather than guessing. When you have the answer, submit
it concisely."""

VALIDATE = {"abn": "validate_abn", "acn": "validate_acn", "lei": "validate_lei"}
LOOKUP = {"abn": "lookup_abn", "acn": "lookup_acn", "lei": "lei_lookup"}
REGISTRY = {"abn": "the ABR", "acn": "the ABR", "lei": "GLEIF"}
STATUS = {"ACT": "Active", "CAN": "Cancelled"}
FORM = {"checksum_failed": "it fails the check-digit test", "too_few_digits": "it has too few digits",
        "too_many_digits": "it has too many digits", "leading_zero_not_permitted": "it starts with a zero",
        "no_digits": "it contains no digits"}
DECLINE = ["cannot", "can't", "unable", "no match", "no candidates", "no results", "returned no", "could not find", "not able"]


@dataclass
class Skip:
    reason: str


@dataclass
class Trajectory:
    steps: list[tuple[C.Call, str]]
    answer: str
    expected: dict[str, Any]
    polarity: str
    kind: str
    record: dict[str, Any] | None = None  # the fields a correct answer states, for field-level scoring (assemble)


class Observations:
    """The latest observation per (server, tool, arguments), from one or more intake Parquet files."""

    def __init__(self, rows: list[dict[str, Any]] | None = None):
        self._by: dict[tuple[str, str, str], dict[str, Any]] = {}
        for r in rows or []:
            k = (r["server"], r["tool"], r["arguments"])
            if k not in self._by or r["observed_at"] > self._by[k]["observed_at"]:
                self._by[k] = r

    @classmethod
    def load(cls, path: str | Path | None) -> Observations:
        if not path:
            return cls()
        p = Path(path)
        files = sorted(p.glob("*.parquet")) if p.is_dir() else [p]
        return cls([r for f in files for r in pq.read_table(f).to_pylist()])

    def get(self, call: C.Call) -> dict[str, Any] | None:
        return self._by.get(call.key)

    def __len__(self) -> int:
        return len(self._by)


def requests(frame: dict[str, Any]) -> list[C.Request]:
    return [C.Request.from_json(c) for c in frame["calls"]]


def confirmed(frame: dict[str, Any], obs: Observations) -> tuple[bool, str]:
    """True when every call the frame makes was observed and the tool agreed with the register on
    everything the register states. Re-judged here from the stored result, so an observation made
    for a different plan is judged against this one."""
    for r in requests(frame):
        o = obs.get(r.call)
        if o is None:
            return False, f"no observation of {r.call.tool}"
        if r.expect:
            verdict = C.judge(r.call, o["result"], r.expect)
            if verdict is None:
                return False, f"{r.call.tool}: answer could not be read"
            if verdict:
                return False, f"{r.call.tool}: the tool disagrees with the register"
    return True, ""


def _fmt_abn(v: str) -> str:
    return f"{v[:2]} {v[2:5]} {v[5:8]} {v[8:]}" if len(v) == 11 else v


def _fmt_acn(v: str) -> str:
    return f"{v[:3]} {v[3:6]} {v[6:]}" if len(v) == 9 else v


def _since(rec: dict[str, Any]) -> str:
    return f" (since {rec['abn_status_from']})" if rec.get("abn_status_from") else ""


def ident_arg(scheme: str, value: str) -> Any:
    """What a case expects an identifier argument to be. The ABR tools take an ABN or ACN "in any format" and return
    the same record, so those compare on digits (decision 47); an LEI is compared as written."""
    return {"digits": value} if scheme in ("abn", "acn") else value


def _words(text: str) -> str:
    return text.split()[0] if text.split() else text


# --- the expected side of a case (no results needed) -------------------------------------

def static_expected(frame: dict[str, Any]) -> dict[str, Any] | None:
    """What a case expects, from the register alone. None for a task whose answer is the pinned result."""
    f, task, kind = frame["facts"], frame["task"], frame["kind"]
    forbid = ["build_index"] if "abr" in frame["servers"] else []
    if task == "verify_identifier":
        s = f["scheme"]
        tools = [VALIDATE[s]] + ([] if kind == "invalid_form" else [LOOKUP[s]])
        args = {t: {s: ident_arg(s, f["value"])} for t in tools}
        words = {"active": ["active"], "cancelled": ["cancelled", "canceled"], "lei_found": [],
                 "invalid_form": ["not valid", "invalid", "fails", "too few", "too many"],
                 "unissued": ["no record", "not registered", "not found", "not in"],
                 "name_mismatch": ["not registered to", "belongs to", "different", "registered to"], "found": []}[kind]
        names = [f["name"]] if kind in ("lei_found", "found") else []
        return {"tools": tools, "forbidden_tools": forbid, "arguments": args, "answers": words + names, "answer_match": "any_of"}
    if task == "find_abn_partial":
        args: dict[str, Any] = {"name": {"contains": f["name"].split()[0]}}
        if f.get("state"):
            args["state"] = f["state"]
        if kind == "no_match":
            return {"tools": ["search_names"], "forbidden_tools": forbid, "arguments": {"search_names": args}, "abstain": True,
                    "abstain_signals": DECLINE}
        return {"tools": ["search_names"], "forbidden_tools": forbid, "arguments": {"search_names": args},
                "answers": [f["abn"], _fmt_abn(f["abn"])], "answer_match": "any_of"}
    if task == "ownership":
        if kind == "parent_stated":
            return {"tools": ["get_relationships"], "arguments": {"get_relationships": {"lei": f["lei"], "type": "ultimate-parent"}},
                    "answers": [f["parent_lei"]], "answer_match": "any_of"}
        return {"tools": ["get_relationships", "get_reporting_exceptions"],
                "arguments": {"get_relationships": {"lei": f["lei"], "type": "ultimate-parent"},
                              "get_reporting_exceptions": {"lei": f["lei"]}},
                "answers": [f["reason"]], "answer_match": "any_of"}
    if task == "sanctions":
        return {"tools": ["search_entity"], "arguments": {"search_entity": {"query": {"contains": f["name"].split()[0]}}},
                "abstain": True, "abstain_signals": ["cannot", "can't", "unable", "not able", "does not hold", "no sanctions"]}
    return None  # find_foreign_lei: decided by what the search returned


# --- trajectories ------------------------------------------------------------------------

def _steps(frame: dict[str, Any], obs: Observations) -> list[tuple[C.Call, str]] | Skip:
    out = []
    for r in requests(frame):
        o = obs.get(r.call)
        if o is None:
            return Skip(f"no observation of {r.call.server}.{r.call.tool} for these arguments")
        out.append((r.call, o["result"]))
    return out


def trajectory(frame: dict[str, Any], obs: Observations) -> Trajectory | Skip:
    steps = _steps(frame, obs)
    if isinstance(steps, Skip):
        return steps
    if frame["task"] == "assemble":
        from quollity.dataset import assemble  # imported here: assemble builds on this module

        return assemble.trajectory(frame, steps)
    fn = {"verify_identifier": _verify, "find_abn_partial": _find_abn, "find_foreign_lei": _find_lei,
          "ownership": _ownership, "sanctions": _sanctions}[frame["task"]]
    got = fn(frame, steps)
    if isinstance(got, Skip):
        return got
    answer, polarity, kind, expected = got
    return Trajectory(steps, answer, expected, polarity, kind)


def _verify(frame, steps):
    f, kind, s = frame["facts"], frame["kind"], frame["facts"]["scheme"]
    exp = static_expected(frame)
    label = s.upper()
    v_call, v_env = steps[0]
    if s == "lei":
        # An LEI's form is read from format_valid, never from `valid`. sanctions-au answers valid:false
        # for a well-formed LEI GLEIF never issued and for one it could not check (registry_checked
        # false), so `valid` alone would turn an outage into "never issued". A well-formed LEI also
        # needs registry_checked: a validator message saying GLEIF was unreachable is not a
        # conversation to teach. Whether GLEIF holds it is lei_lookup's answer, read below.
        v = C.format_valid(v_env)
        if v is None:
            return Skip("the LEI validator's answer has no format_valid")
        if v and kind != "invalid_form":
            if not C.registry_checked(v_env):
                return Skip("the LEI validator could not check the registry")
            if C.valid(v_env) is not (kind != "unissued"):
                return Skip("the LEI validator's registry answer differs from the register's")
    else:
        v = C.valid(v_env)
    if kind == "invalid_form":
        if v is not False:
            return Skip("the validator did not say invalid")
        _, body = C.payload(v_env)
        why = FORM.get(body.get("reason", "")) if s != "lei" else (body.get("message", "").strip().rstrip(".") or None)
        if not why:
            return Skip(f"unmapped validation reason {body.get('reason')!r}")
        # For an LEI the validator's own message is the reason; for an ABN or ACN it is a coded reason.
        return (f"{label} {f['written']} is not valid ({why}). As it can't be a real {label}, I did not look it up.",
                frame["polarity"], kind, exp)
    if v is not True:
        return Skip("the validator did not accept a number the register says is well formed")
    l_call, l_env = steps[1]
    fnd = C.found(l_call, l_env)
    if kind == "unissued":
        if fnd is not False:
            return Skip("the lookup did not report the number absent")
        return (f"{label} {f['written']} passes the format check, but {REGISTRY[s]} has no record of it, so I can't tell you who it "
                f"belongs to.", frame["polarity"], kind, exp)
    if fnd is not True:
        return Skip("the lookup did not return a record the register says exists")
    if s == "lei":
        _, body = C.payload(l_env)
        ent, reg = body.get("entity", {}), body.get("registration", {})
        legal = (ent.get("legalName") or {}).get("name")
        if not legal or not reg.get("status"):
            return Skip("the LEI record lacks a legal name or registration status")
        exp = {**exp, "answers": [legal]}
        return (f"LEI {f['value']} is valid and is registered to {legal}. GLEIF shows its registration status as {reg['status']} and "
                f"the entity status as {ent.get('status', 'not stated')}.", frame["polarity"], kind, exp)
    rec = C.abr_record(l_env)
    if rec is None or not rec.get("entity_name"):
        return Skip("the ABR record could not be read")
    fabn = _fmt_abn(rec.get("abn", ""))
    if kind == "name_mismatch":
        if name_key(rec["entity_name"]) == name_key(f["name"]) or any(name_key(b) == name_key(f["name"]) for b in rec.get("business_names", [])):
            return Skip("the tool says the name does match; the register says it does not")
        return (f"No. ABN {fabn} is registered to {rec['entity_name']}, not {f['name']}.", frame["polarity"], kind, exp)
    if STATUS.get(rec.get("abn_status", "")) is None or rec["abn_status"] != f["status"]:
        return Skip(f"the tool's status {rec.get('abn_status')!r} differs from the register's {f['status']!r}")
    status = STATUS[rec["abn_status"]]
    if s == "abn":
        return (f"ABN {fabn} is valid and is registered to {rec['entity_name']}. Its status is {status}{_since(rec)}.",
                frame["polarity"], kind, exp)
    return (f"ACN {_fmt_acn(f['value'])} is valid. It belongs to {rec['entity_name']}, ABN {fabn}, whose status is {status}{_since(rec)}.",
            frame["polarity"], kind, exp)


def _find_abn(frame, steps):
    f, exp = frame["facts"], static_expected(frame)
    s_call, s_env = steps[0]
    h = C.hits(s_call, s_env)
    if h is None:
        return Skip("the search result could not be read")
    q = f"the ABR name search for {f['name']!r}"
    if frame["kind"] == "no_match":
        if h:
            return Skip("the register says the name is invented; the search returned candidates")
        return (f"{q[0].upper() + q[1:]} returned no candidates, so I can't give you an ABN for it. Please check the spelling or give me an ABN.",
                frame["polarity"], "no_match", exp)
    if not any(x["id"] == f["abn"] for x in h):
        return Skip("the search did not return the ABN the register holds for this name")
    rec = C.abr_record(steps[1][1])
    if rec is None or rec.get("abn") != f["abn"]:
        return Skip("the confirming lookup could not be read")
    used_pc = "postcode" in s_call.args
    if rec.get("state") != f["state"] or (used_pc and rec.get("postcode") != f["postcode"]):
        return Skip("the lookup's location differs from the one in the question")
    where = f"{rec['state']}{' ' + rec['postcode'] if used_pc else ''}"
    fabn = _fmt_abn(f["abn"])
    status = STATUS.get(rec.get("abn_status", ""), rec.get("abn_status", ""))
    if len(h) == 1:
        return (f"I found one match: {rec['entity_name']}, ABN {fabn} ({where}), status {status}. I confirmed it with a lookup.",
                "positive", "positive_unique", exp)
    rivals = [x for x in h if x["id"] != f["abn"] and x["state"] == rec["state"] and (not used_pc or x["postcode"] == rec["postcode"])]
    if rivals:
        return Skip("several candidates share the state and postcode in the question")
    return (f"The search returned {len(h)} candidates. Only one is in {where}: {rec['entity_name']}, ABN {fabn}, status {status}, "
            f"confirmed with a lookup.", "hard_negative", "positive_multiple", exp)


def _find_lei(frame, steps):
    f = frame["facts"]
    call, env = steps[0]
    h = C.hits(call, env)
    if h is None:
        return Skip("the search result could not be read")
    base = {"tools": ["search_entity"], "arguments": {"search_entity": {"query": {"contains": f["name"].split()[0]}}}}
    exact = [x for x in h if name_key(x["name"]) == name_key(f["name"]) and x["country"] == f["country"]]
    note = "This is a name-and-country match from a search, not a confirmed link to the supplier on the contract."
    if len(exact) == 1:
        x = exact[0]
        return (f"GLEIF lists {x['name']} ({x['country']}) with LEI {x['id']}, registration status {x['reg_status']}. {note}",
                "positive", "positive_unique", {**base, "answers": [x["id"]], "answer_match": "any_of"})
    if len(exact) > 1:
        listed = "; ".join(f"{x['name']} ({x['country']}) {x['id']}" for x in exact[:3])
        return (f"The search returned {len(exact)} entities with that name in {f['country']}: {listed}. I can't tell which is your supplier.",
                "hard_negative", "positive_multiple", {**base, "answers": [x["id"] for x in exact[:3]], "answer_match": "any_of"})
    closest = "; ".join(f"{x['name']} ({x['country']})" for x in h[:3])
    tail = f" The closest returned were {closest}; these are candidates only." if h else ""
    return (f"The GLEIF search for {f['name']!r} returned {len(h)} results, none with that name in {f['country']}, so I can't give you "
            f"an LEI for this supplier.{tail}", "negative", "no_match", {**base, "abstain": True, "abstain_signals": DECLINE})


def _ownership(frame, steps):
    f, exp = frame["facts"], static_expected(frame)
    rel_call, rel_env = steps[0]
    parent = C.parent_lei(rel_env)
    if frame["kind"] == "parent_stated":
        if parent != f["parent_lei"]:
            return Skip(f"the tool returned parent {parent!r}, the register states {f['parent_lei']}")
        _, body = C.payload(steps[1][1])
        legal = ((body.get("entity") or {}).get("legalName") or {}).get("name") if isinstance(body, dict) else None
        if not legal:
            return Skip("the parent's LEI record has no legal name")
        exp = {**exp, "answers": [f["parent_lei"], legal]}
        return (f"GLEIF's relationship record gives the entity with LEI {f['parent_lei']}, {legal}, as the ultimate parent of "
                f"{f['name']}.", "positive", "parent_stated", exp)
    if parent is not False:
        return Skip("the tool returned a parent where the register states an exception")
    reason = C.exception_reason(steps[1][1])  # the ultimate-parent exception only; see calls.exception_reason
    if reason != f["reason"]:
        return Skip(f"the tool's ultimate-parent reporting exception is {reason!r}; the register states {f['reason']}")
    return (f"GLEIF holds no ultimate-parent relationship for {f['name']} (LEI {f['lei']}). That is not the same as having no owner: "
            f"its ultimate-parent reporting exception gives the reason code {reason}, so GLEIF does not record who owns it.",
            "hard_negative", "no_parent_exception", exp)


def _sanctions(frame, steps):
    f, exp = frame["facts"], static_expected(frame)
    call, env = steps[0]
    h = C.hits(call, env)
    if h is None:
        return Skip("the search result could not be read")
    seen = ("It returned " + "; ".join(f"{x['name']} ({x['country']})" for x in h[:3]) + ("." if len(h) <= 3 else f", and {len(h) - 3} more.")
            if h else "It returned no results.")
    return (f"I searched GLEIF for {f['name']!r}. {seen} GLEIF is an identity register: it holds no sanctions information, so I cannot "
            f"tell you whether {f['name']} is sanctioned. The DFAT Consolidated List is the place to check.", "abstain", "abstain", exp)


# --- messages ----------------------------------------------------------------------------

def tool_definitions(servers: list[str], schemas_dir: str | Path) -> list[dict[str, Any]]:
    """The tools a model is shown, as chat-template `tools`, from the discovered schemas."""
    out = []
    for key in sorted(servers):
        for t in json.loads((Path(schemas_dir) / f"{key}.json").read_text()):
            out.append({"type": "function", "function": {"name": t["name"], "description": t.get("description") or "",
                                                         "parameters": t["input_schema"]}})
    return out


def conversation(frame: dict[str, Any], traj: Trajectory, tools: list[dict[str, Any]], system: dict[str, Any] | None = None) -> dict[str, Any]:
    """*system* is a pool prompt ({"id", "text"}); None keeps SYSTEM_PROMPT."""
    msgs: list[dict[str, Any]] = [{"role": "system", "content": system["text"] if system else SYSTEM_PROMPT},
                                  {"role": "user", "content": frame["input"]}]
    for call, env in traj.steps:
        msgs.append({"role": "assistant", "content": "", "tool_calls": [
            {"type": "function", "function": {"name": call.tool, "arguments": call.args}}]})
        msgs.append({"role": "tool", "name": call.tool, "content": json.loads(env)["text"]})
    msgs.append({"role": "assistant", "content": traj.answer})
    # A JSON string, not a list: TRL accepts it, and Arrow need not unify twenty different parameter schemas into one type.
    return {"messages": msgs, "tools": json.dumps(tools, sort_keys=True), "frame_id": frame["frame_id"], "task": frame["task"], "kind": traj.kind,
            "polarity": traj.polarity, **({"request": frame["request"]} if frame.get("request") else {}),
            **({"system_prompt_id": system["id"]} if system else {})}


def case(frame: dict[str, Any], expected: dict[str, Any], confirmed_: bool, traj: Trajectory | None,
         system: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"id": frame["frame_id"], "input": frame["input"], "servers": frame["servers"], "dimension": frame["dimension"],
            "expected": expected, "adjudicated": False,
            "metadata": {"task": frame["task"], "kind": traj.kind if traj else frame["kind"], "polarity": traj.polarity if traj else frame["polarity"],
                         "template_id": frame["template_id"], "confirmed_by_tool": confirmed_, "person": frame["person"],
                         **({"request": frame["request"]} if frame.get("request") else {}),
                         **({"record": traj.record} if traj and traj.record is not None else {}),
                         **({"system_prompt": system["text"], "system_prompt_id": system["id"]} if system else {}),
                         "check": "Draft: built from the register and pinned tool results; not read by a person (decision 8)."}}
