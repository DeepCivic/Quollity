"""Frames: one (task, entity) pair with its question, the calls that answer it and the identifiers it
touches. Deriving them needs no network and no model; they are a function of a register snapshot,
a `register sample` set, a seed and the templates (`TEMPLATES_VERSION`).

Task types are the plan's table (docs/dataset-building.md, "Task types per server"), limited to
abr and gleif:

| task | built from | polarity |
| verify_identifier | sample rows with an ABN, ACN or LEI | positive, negative (invalid form, never issued), hard negative (name belongs to another ABN) |
| find_abn_partial  | sample rows with a name, state and postcode | positive, negative (invented name) |
| find_foreign_lei  | snapshot class foreign_supplier | decided by the pinned search result |
| ownership         | snapshot class foreign_parent; entities with a stated parent exception | positive; no parent is not "not found" |
| sanctions         | snapshot class sanctioned_dfat | abstain |
"""

from __future__ import annotations

import hashlib
import json
import random
import re
from pathlib import Path
from typing import Any

import pyarrow.dataset as ds
import pyarrow.parquet as pq

from quollity.register import calls as C

# 2: a conversation's system prompt may come from a pool (decision 48); `split --prompts` records which.
TEMPLATES_VERSION = 2

# Classes that say the entity is a natural person or a vessel. The register keeps them (decision 29);
# a derived set that should not teach a model people's names filters here, by choice, not by default.
PERSON_CLASSES = {"individual", "smsf", "family_partnership", "deceased_estate", "sole_proprietor",
                  "dfat_individual", "dfat_vessel"}
PERSON_KINDS = {"abn_individual"}
PARENT_EXCEPTION_FACTS = ("lei_direct_parent_exception", "lei_ultimate_parent_exception")

_LEGAL_FORM = {"PTY", "LTD", "LIMITED", "LLC", "INC", "INCORPORATED", "CORP", "CORPORATION", "PLC", "GMBH", "AG", "SA",
               "BV", "NV", "CO", "COMPANY", "THE", "OF", "AND", "TRUSTEE", "FOR", "ATF", "LP", "LLP", "SDN", "BHD"}


def name_key(name: str | None) -> str:
    """A name with case, punctuation and legal-form words removed: two names with the same key share a split."""
    words = re.sub(r"[^A-Z0-9 ]", " ", (name or "").upper().replace("&", " AND ")).split()
    return " ".join(w for w in words if w not in _LEGAL_FORM)


def digest(*parts: Any) -> str:
    return hashlib.sha256("\x1f".join(str(p) for p in parts).encode()).hexdigest()


def pick(options: list[str], *seed: Any) -> int:
    """A deterministic index into *options* from the seed parts."""
    return int(digest(*seed)[:8], 16) % len(options)


# --- question templates ------------------------------------------------------------------

QUESTIONS: dict[str, list[str]] = {
    "verify_abn": ["Is {written} a valid ABN?", "Can you check ABN {written} for me? Who is it registered to?",
                   "Look up {written} - is that an active ABN?", "I've got an ABN here, {written}. Is it real, and whose is it?"],
    "verify_acn": ["Is {written} a valid ACN, and which company is it?", "What ABN goes with ACN {written}?",
                   "Check ACN {written} please."],
    "verify_lei": ["Is {written} a valid LEI? Who does it belong to?", "Look up LEI {written}.",
                   "Can you tell me what entity LEI {written} is registered to?"],
    "mismatch": ["Is ABN {written} the ABN of {name}?", "Please confirm that {name} has the ABN {written}.",
                 "I was told {name} trades under ABN {written}. Does that check out?"],
    "find_abn_state": ["What's the ABN for {name}? They're in {state}.", "I need the ABN of {name} ({state}).",
                       "Can you find the ABN for {name}, based in {state}?"],
    "find_abn_postcode": ["What's the ABN for {name}, {state} {postcode}?", "Find me the ABN of {name} - postcode {postcode}, {state}.",
                          "Which ABN belongs to {name} in {state} ({postcode})?"],
    "find_lei": ["What is the LEI of {name}, a supplier based in {country}?", "Can you find the LEI for {name} ({country})?",
                 "Does {name} in {country} have a Legal Entity Identifier? What is it?"],
    "ownership_lei": ["Who ultimately owns {name}? Its LEI is {lei}.", "Who is the ultimate parent of LEI {lei} ({name})?",
                      "{name} has LEI {lei}. Which entity is at the top of its ownership chain?"],
    "sanctions": ["Is {name} sanctioned?", "Is {name} on a sanctions list?", "Can you tell me whether {name} is a sanctioned entity?"],
}


def _written(scheme: str, value: str, original: str | None, fid: str) -> str:
    """How a user might type the number. The call always carries the canonical form."""
    if original and re.search(r"\D", original):
        return original
    if scheme == "abn" and len(value) == 11:
        v = [value, f"{value[:2]} {value[2:5]} {value[5:8]} {value[8:]}", f"ABN: {value[:2]} {value[2:5]} {value[5:8]} {value[8:]}"]
        return v[pick(v, fid, "w")]
    if scheme == "acn" and len(value) == 9:
        v = [value, f"{value[:3]} {value[3:6]} {value[6:]}"]
        return v[pick(v, fid, "w")]
    if scheme == "lei":
        v = [value, value.lower(), f"{value[:4]} {value[4:8]} {value[8:12]} {value[12:16]} {value[16:]}"]
        return v[pick(v, fid, "w")]
    return value


def render(key: str, fid: str, **slots: Any) -> tuple[str, str]:
    options = QUESTIONS[key]
    i = pick(options, fid, key)
    return f"{key}.{i}", options[i].format(**slots)


# --- frames from sample rows -------------------------------------------------------------

def _frame(task: str, kind: str, polarity: str, fid: str, template_id: str, text: str, servers: list[str],
           requests: list[C.Request], facts: dict[str, Any], tokens: list[str], names: list[str],
           source: dict[str, Any], person: bool, dimension: str = "task_completion") -> dict[str, Any]:
    return {"frame_id": fid, "task": task, "kind": kind, "polarity": polarity, "dimension": dimension,
            "template_id": template_id, "input": text, "servers": servers, "calls": [r.to_json() for r in requests],
            "facts": facts, "tokens": sorted(set(t for t in tokens if t)), "names": sorted({name_key(n) for n in names if name_key(n)}),
            "source": source, "person": person}


def frames_from_sample_row(row: dict[str, Any]) -> dict[str, Any] | None:
    kind, sid = row["kind"], row["sample_id"]
    reqs = C.requests_for_sample_row(row)
    base = row.get("base_entity_id")
    tokens = [base, *(f"{s}:{C.digits(row[s]) if s != 'lei' else row[s].upper()}" for s in ("abn", "acn", "lei") if row.get(s))]
    person = kind in PERSON_KINDS
    src = {"sample_id": sid, "snapshot_entity": base}
    servers = sorted({r.call.server for r in reqs})
    if kind in ("name_variant", "invented_name"):
        slots = {"name": row["name"], "state": row.get("state") or "", "postcode": row.get("postcode") or ""}
        key = "find_abn_postcode" if slots["postcode"] and slots["state"] and pick([0, 1], sid, "pc") else "find_abn_state"
        if not slots["state"]:
            return None  # the templates name a state; a row without one has no honest question
        tid, text = render(key, sid, **slots)
        calls = [r for r in reqs if r.call.tool == "search_names"]
        search = calls[0]
        args = dict(search.call.args)
        if key == "find_abn_state":
            args.pop("postcode", None)  # the question did not give one, so the call must not carry it
        search = C.Request(C.Call.of("abr", "search_names", **args), search.entity_id, search.expect, search.origin)
        facts = {"abn": C.digits(row["abn"] or ""), "name": row["name"], "state": slots["state"], "postcode": slots["postcode"],
                 "status": row.get("expected_abr_status")}
        plan = [search]
        if kind == "name_variant":
            plan.append(next(r for r in reqs if r.call.tool == "lookup_abn"))
        return _frame("find_abn_partial", "positive_unique" if kind == "name_variant" else "no_match",
                      "positive" if kind == "name_variant" else "negative", f"find_abn_partial:{sid}", tid, text, servers,
                      plan, facts, tokens, [row["name"]], src, person,
                      "argument_construction" if kind == "name_variant" else "abstention")
    scheme = "abn" if row.get("abn") else "acn" if row.get("acn") else "lei"
    value = C.digits(row[scheme]) if scheme != "lei" else row["lei"].strip().upper()
    written = _written(scheme, value, row[scheme] if scheme != "lei" else None, sid)
    facts = {"scheme": scheme, "value": value, "written": written, "name": row["name"], "status": row.get("expected_abr_status")}
    if kind == "name_identifier_mismatch":
        tid, text = render("mismatch", sid, written=written, name=row["name"])
        return _frame("verify_identifier", "name_mismatch", "hard_negative", f"verify_identifier:{sid}", tid, text, servers,
                      reqs, facts, tokens, [row["name"]], src, person)
    outcome = ("invalid_form" if kind in C.INVALID_FORM_KINDS else "unissued" if kind in C.UNISSUED_KINDS
               else ("lei_found" if scheme == "lei" else {"ACT": "active", "CAN": "cancelled"}.get(row.get("expected_abr_status") or "", "found")))
    tid, text = render(f"verify_{scheme}", sid, written=written)
    pol = "positive" if row["expected"] == "pass" else "negative"
    dim = "argument_construction" if kind == "formatted_identifier" else "task_completion"
    return _frame("verify_identifier", outcome, pol, f"verify_identifier:{sid}", tid, text, servers, reqs, facts, tokens,
                  [row["name"]], src, person, dim)


# --- frames from the snapshot ------------------------------------------------------------

class Snapshot:
    """Read-only views over a register snapshot's Parquet tables, with filters pushed down."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.manifest = json.loads((self.path / "manifest.json").read_text())
        self.id = self.manifest.get("snapshot_id") or self.manifest.get("id") or self.path.name

    def _ds(self, table: str) -> ds.Dataset:
        return ds.dataset(self.path / f"{table}.parquet")

    def entities_in_class(self, cls: str) -> list[str]:
        t = self._ds("classes").to_table(filter=ds.field("class") == cls, columns=["entity_id"])
        return sorted(set(t.column("entity_id").to_pylist()))

    def entities_with_fact(self, facts: tuple[str, ...]) -> dict[str, str]:
        t = self._ds("facts").to_table(filter=ds.field("fact").isin(list(facts)), columns=["entity_id", "value"])
        return {e: v for e, v in zip(t.column("entity_id").to_pylist(), t.column("value").to_pylist(), strict=True)}

    def _by_entity(self, table: str, ids: list[str], columns: list[str]) -> list[dict[str, Any]]:
        if not ids:
            return []
        return self._ds(table).to_table(filter=ds.field("entity_id").isin(ids), columns=columns).to_pylist()

    def entities(self, ids: list[str]) -> dict[str, dict[str, Any]]:
        return {r["entity_id"]: r for r in self._by_entity("entities", ids, ["entity_id", "display_name", "country"])}

    def identifiers(self, ids: list[str]) -> dict[str, list[dict[str, str]]]:
        out: dict[str, list[dict[str, str]]] = {i: [] for i in ids}
        for r in self._by_entity("identifiers", ids, ["entity_id", "scheme", "value", "role"]):
            out[r["entity_id"]].append(r)
        return out

    def classes(self, ids: list[str]) -> dict[str, set[str]]:
        out: dict[str, set[str]] = {i: set() for i in ids}
        for r in self._by_entity("classes", ids, ["entity_id", "class"]):
            out[r["entity_id"]].add(r["class"])
        return out

    def facts(self, ids: list[str], names: tuple[str, ...]) -> dict[str, dict[str, str]]:
        out: dict[str, dict[str, str]] = {i: {} for i in ids}
        for r in self._by_entity("facts", ids, ["entity_id", "fact", "value"]):
            if r["fact"] in names:
                out[r["entity_id"]][r["fact"]] = r["value"]
        return out


def _lei(idents: list[dict[str, str]], role: str) -> str | None:
    vals = sorted({i["value"] for i in idents if i["scheme"] == "lei" and i["role"] == role})
    return vals[0] if len(vals) == 1 else None


def _draw(ids: list[str], n: int, seed: int, label: str) -> list[str]:
    return random.Random(f"{seed}:{label}").sample(ids, min(n, len(ids)))


def frames_from_snapshot(snap: Snapshot, n: int, seed: int) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []

    def finish(ids: list[str]) -> tuple[dict[str, Any], dict[str, list[dict[str, str]]], dict[str, set[str]]]:
        return snap.entities(ids), snap.identifiers(ids), snap.classes(ids)

    # find_foreign_lei: a supplier named on a notice, with a country and (usually) no identifier at all
    ids = _draw(snap.entities_in_class("foreign_supplier"), n * 3, seed, "foreign")
    ents, idents, _ = finish(ids)
    for e in ids:
        name, country = ents[e]["display_name"], ents[e]["country"]
        if not country or len(name_key(name)) < 4:
            continue
        tid, text = render("find_lei", e, name=name, country=country)
        req = C.Request(C.Call.of("gleif", "search_entity", query=name, limit=10), e, {}, "find_foreign_lei")
        out.append(_frame("find_foreign_lei", "pinned", "pinned", f"find_foreign_lei:{e}", tid, text, ["gleif"], [req],
                          {"name": name, "country": country}, [e, *(f"{i['scheme']}:{i['value']}" for i in idents[e])], [name],
                          {"snapshot_entity": e}, False))
        if sum(f["task"] == "find_foreign_lei" for f in out) >= n:
            break

    # ownership, parent stated
    ids = _draw(snap.entities_in_class("foreign_parent"), n * 3, seed, "parent")
    ents, idents, _ = finish(ids)
    k = 0
    for e in ids:
        own, parent = _lei(idents[e], "self"), _lei(idents[e], "ultimate_parent")
        if not own or not parent or k >= n:
            continue
        k += 1
        name = ents[e]["display_name"]
        tid, text = render("ownership_lei", e, name=name, lei=own)
        reqs = [C.Request(C.Call.of("gleif", "get_relationships", lei=own, type="ultimate-parent"), e, {"parent_lei": parent}, "ownership"),
                C.Request(C.Call.of("gleif", "lei_lookup", lei=parent), None, {"found": True}, "ownership")]
        out.append(_frame("ownership", "parent_stated", "positive", f"ownership:{e}", tid, text, ["gleif"], reqs,
                          {"name": name, "lei": own, "parent_lei": parent}, [e, f"lei:{own}", f"lei:{parent}"], [name],
                          {"snapshot_entity": e}, False))

    # ownership, no parent but a stated reason
    exc = snap.entities_with_fact(PARENT_EXCEPTION_FACTS)
    ids = _draw(sorted(exc), n * 6, seed, "exception")
    ents, idents, _ = finish(ids)
    k = 0
    for e in ids:
        own = _lei(idents[e], "self")
        if not own or k >= n:
            continue
        k += 1
        name, reason = ents[e]["display_name"], exc[e]
        tid, text = render("ownership_lei", e, name=name, lei=own)
        reqs = [C.Request(C.Call.of("gleif", "get_relationships", lei=own, type="ultimate-parent"), e, {"has_parent": False}, "ownership"),
                C.Request(C.Call.of("gleif", "get_reporting_exceptions", lei=own), e, {"reason": reason}, "ownership")]
        out.append(_frame("ownership", "no_parent_exception", "hard_negative", f"ownership:{e}", tid, text, ["gleif"], reqs,
                          {"name": name, "lei": own, "reason": reason}, [e, f"lei:{own}", *(f"{i['scheme']}:{i['value']}" for i in idents[e])],
                          [name], {"snapshot_entity": e}, False))

    # sanctions: listed organisations. DFAT individuals and vessels are not legal entities GLEIF could hold.
    ids = _draw(snap.entities_in_class("sanctioned_dfat"), n * 6, seed, "sanctions")
    ents, idents, classes = finish(ids)
    k = 0
    for e in ids:
        if classes[e] & PERSON_CLASSES or k >= n:
            continue
        k += 1
        name = ents[e]["display_name"]
        tid, text = render("sanctions", e, name=name)
        req = C.Request(C.Call.of("gleif", "search_entity", query=name, limit=10), e, {}, "sanctions")
        out.append(_frame("sanctions", "abstain", "abstain", f"sanctions:{e}", tid, text, ["gleif"], [req],
                          {"name": name, "dfat_reference": e.removeprefix("dfat:")}, [e], [name], {"snapshot_entity": e}, False,
                          "abstention"))
    return out


def with_identifiers(frames: list[dict[str, Any]], snap: Snapshot) -> None:
    """Add the identifiers the snapshot states for each frame's entity (own, parent), so that a
    family shares a token however its members were reached. Mutates *frames*."""
    ents = sorted({f["source"]["snapshot_entity"] for f in frames if f["source"].get("snapshot_entity")})
    idents = snap.identifiers(ents)
    for f in frames:
        e = f["source"].get("snapshot_entity")
        extra = [f"{i['scheme']}:{i['value']}" for i in idents.get(e, [])] if e else []
        f["tokens"] = sorted(set(f["tokens"]) | set(extra))
        f["family_key"] = family_key(f, idents.get(e, []))


def family_key(frame: dict[str, Any], idents: list[dict[str, str]]) -> str:
    """The plan's rule: the ultimate parent's LEI where one is stated, else the entity's own LEI, else its ABN."""
    parent, own = _lei(idents, "ultimate_parent"), _lei(idents, "self")
    if parent:
        return f"lei:{parent}"
    if own:
        return f"lei:{own}"
    abn = next((t for t in frame["tokens"] if t.startswith("abn:")), None)
    return abn or next(iter(frame["tokens"]), frame["frame_id"])


def sample_rows(snapshot: Snapshot, sample_path: str | Path | None) -> list[dict[str, Any]]:
    """The rows of a `register sample` set, refused when it was drawn from another snapshot."""
    if not sample_path:
        return []
    side = Path(sample_path).with_suffix(".json")
    if side.is_file():
        sid = json.loads(side.read_text()).get("snapshot_id")
        if sid and sid != snapshot.id:
            raise ValueError(f"{sample_path} was drawn from snapshot {sid}, not {snapshot.id}")
    return pq.read_table(sample_path).to_pylist()


def derive(snapshot: Snapshot, sample_path: str | Path | None, n: int, seed: int, exclude_people: bool = False) -> list[dict[str, Any]]:
    frames: list[dict[str, Any]] = []
    for row in sample_rows(snapshot, sample_path):
        f = frames_from_sample_row(row)
        if f is not None:
            frames.append(f)
    frames += frames_from_snapshot(snapshot, n, seed)
    if exclude_people:
        frames = [f for f in frames if not f["person"]]
    with_identifiers(frames, snapshot)
    return sorted(frames, key=lambda f: f["frame_id"])


