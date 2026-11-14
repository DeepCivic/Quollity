"""A tiny register snapshot, a sample set and a stand-in for the live registers, all invented.

`World.answer(call)` returns an envelope in the shape the real servers use (abr from the pinned
source, gleif from a read-only call on 2026-11-14), so `trajectory` is exercised on realistic text.
Nothing here says anything about the real registers.
"""

import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from mlops.register.calls import Call, Request


def env(payload, error=False) -> str:
    return json.dumps({"is_error": error, "text": json.dumps(payload, indent=2)}, sort_keys=True)


def abn(n: int) -> str:
    return f"{4_100_000_0000 + n:011d}"


def sample_row(sid, kind, expected="pass", **kw):
    base = dict(sample_id=sid, expected=expected, kind=kind, name="ACME", abn=None, acn=None, lei=None, state="NSW", postcode="2000",
                country="AU", base_entity_id=None, expected_abr_status=None, fail_reason=None, mutation=None, label_source="record")
    return base | kw


# (entity id, ABN, name, state, postcode, status)
ENTITIES = [(f"abn:{abn(i)}", abn(i), f"{n} PTY LTD", st, pc, status) for i, (n, st, pc, status) in enumerate([
    ("ALPHA TRADING", "NSW", "2000", "ACT"), ("BRAVO ENGINEERING", "VIC", "3000", "CAN"), ("CHARLIE FOODS", "QLD", "4000", "ACT"),
    ("DELTA LOGISTICS", "WA", "6000", "ACT"), ("ECHO CONSULTING", "SA", "5000", "CAN"), ("FOXTROT ENERGY", "TAS", "7000", "ACT"),
    ("GOLF SYSTEMS", "NSW", "2010", "ACT"), ("HOTEL SUPPLY", "VIC", "3010", "CAN"), ("INDIA MINING", "QLD", "4010", "ACT"),
    ("JULIET DESIGN", "WA", "6010", "ACT"), ("KILO FREIGHT", "SA", "5010", "ACT"), ("LIMA ROBOTICS", "TAS", "7010", "CAN")])]
LEI_OWN, LEI_PARENT = "254900JFTZ70FK3VXK59", "969500MOCLNQFNZN0D63"
LEI_EXC = "549300QZ5ZJ6OI016419"


def sample_rows():
    rows = []
    for i, (eid, a, name, st, pc, status) in enumerate(ENTITIES):
        rows.append(sample_row(f"p{i:02d}", "abn_exact", abn=a, name=name, state=st, postcode=pc, base_entity_id=eid, expected_abr_status=status))
    e0, e1, e2, e3 = ENTITIES[:4]
    rows += [
        sample_row("q00", "abn_checksum_invalid", "fail", abn=e0[1][1] + e0[1][0] + e0[1][2:], name=e0[2], base_entity_id=e0[0]),
        sample_row("q01", "identifier_truncated", "fail", abn=e1[1][:-1], name=e1[2], base_entity_id=e1[0]),
        sample_row("q02", "abn_valid_unissued", "fail", abn=abn(900), name="NOVEL WIDGETS PTY LTD", state=None, postcode=None),
        sample_row("q03", "name_identifier_mismatch", "fail", abn=e2[1], name=e3[2], base_entity_id=e2[0]),
        sample_row("q04", "name_variant", abn=e3[1], name=e3[2].removesuffix(" PTY LTD"), state=e3[3], postcode=e3[4], base_entity_id=e3[0],
                   expected_abr_status=e3[5]),
        sample_row("q05", "invented_name", "fail", name="KREDRIZHOX CONSULTING PTY LTD", state="QLD", postcode=None),
        sample_row("q06", "lei_valid_unissued", "fail", lei="7LTWFZYICNSX8D621K86", name="GHOST HOLDINGS", state=None, postcode=None),
        sample_row("q07", "lei_exact", lei=LEI_OWN, name="COLAS AUSTRALIA GROUP PTY LTD", base_entity_id="abn:11000388161", state=None, postcode=None),
    ]
    return rows


SUPPLIERS = [("austender:s1", "PINGAR INTERNATIONAL LIMITED", "NZ"), ("austender:s2", "JACSUI SDN. BERHAD", "MY"),
             ("austender:s3", "NORTHERN LIGHTS GMBH", "DE"), ("austender:s4", "OBSCURE TRADING CO", "SG")]


def write_snapshot(root: Path) -> Path:
    snap = root / "snapshot"
    snap.mkdir()
    ents = [(e[0], e[2], "AU") for e in ENTITIES] + [(s[0], s[1], s[2]) for s in SUPPLIERS] + [
        ("abn:11000388161", "COLAS AUSTRALIA GROUP PTY LTD", "AU"), ("abn:11001046680", "FLYING BARK PRODUCTIONS PTY LTD", "AU"),
        ("dfat:2780", "BANK ROSSIYA", None), ("dfat:100", "Nazir Mohammad Abdul Basir", None)]
    classes = [(s[0], "foreign_supplier") for s in SUPPLIERS] + [("abn:11000388161", "foreign_parent"), ("dfat:2780", "sanctioned_dfat"),
                                                                    ("dfat:100", "sanctioned_dfat"), ("dfat:100", "dfat_individual")]
    idents = [(e[0], "abn", e[1], "self") for e in ENTITIES] + [
        ("abn:11000388161", "lei", LEI_OWN, "self"), ("abn:11000388161", "lei", LEI_PARENT, "ultimate_parent"),
        ("abn:11000388161", "lei", LEI_PARENT, "direct_parent"), ("abn:11001046680", "lei", LEI_EXC, "self")]
    facts = [("abn:11001046680", "lei_direct_parent_exception", "NATURAL_PERSONS")]

    def put(name, cols, rows):
        pq.write_table(pa.table({c: [r[i] for r in rows] for i, c in enumerate(cols)}), snap / f"{name}.parquet")

    put("entities", ["entity_id", "display_name", "country"], ents)
    put("classes", ["entity_id", "class"], classes)
    put("identifiers", ["entity_id", "scheme", "value", "role"], idents)
    put("facts", ["entity_id", "fact", "value"], facts)
    (snap / "manifest.json").write_text(json.dumps({"snapshot_id": "fixture-1"}))
    return snap


class World:
    """What the invented registers hold. Change a field to make the tool disagree with the snapshot."""

    def __init__(self):
        self.abns = {e[1]: {"abn": e[1], "abn_status": e[5], "abn_status_from": "2001-02-03", "entity_name": e[2], "entity_type": "Australian Private Company",
                            "business_names": [], "state": e[3], "postcode": e[4]} for e in ENTITIES}
        self.well_formed_abns = set(self.abns) | {abn(900)}
        self.leis = {LEI_OWN: "COLAS AUSTRALIA GROUP PTY LTD", LEI_PARENT: "COLAS S.A."}
        self.well_formed_leis = set(self.leis) | {"7LTWFZYICNSX8D621K86"}
        self.parent = {LEI_OWN: LEI_PARENT}
        self.exceptions: dict[str, str] = {}   # the real tool did not return NATURAL_PERSONS for LEI_EXC (2026-11-14)
        self.search_entity = {"PINGAR INTERNATIONAL LIMITED": [("Pingar International Limited", "NZ", "LEI000000000000PINGA", "ISSUED")],
                              "JACSUI SDN. BERHAD": [("JACSUI HOLDINGS BERHAD", "MY", "LEI000000000000JACSU", "LAPSED")],
                              "NORTHERN LIGHTS GMBH": [], "OBSCURE TRADING CO": [], "BANK ROSSIYA": [("BANK ROSSIYA", "RU", "LEI000000000000ROSSI", "ISSUED")]}

    def answer(self, call: Call) -> str:
        a, t = call.args, call.tool
        if t == "validate_abn":
            ok = a["abn"] in self.well_formed_abns
            return env({"input": a["abn"], "valid": ok, "reason": "ok" if ok else ("too_few_digits" if len(a["abn"]) < 11 else "checksum_failed")})
        if t == "lookup_abn":
            rec = self.abns.get(a["abn"])
            return env({"found": True, "record": rec} if rec else {"found": False, "reason": "not_registered", "abn": a["abn"]})
        if t == "search_names":
            hits = [{"abn": r["abn"], "name": r["entity_name"], "state": r["state"], "postcode": r["postcode"]}
                    for r in self.abns.values() if a["name"].upper() in r["entity_name"]]
            return env({"query": a["name"], "count": len(hits), "results": hits})
        if t == "validate_lei":
            ok = a["lei"] in self.well_formed_leis
            return env({"lei": a["lei"], "valid": ok, "message": "Valid LEI" if ok else "Invalid check digits"})
        if t == "lei_lookup":
            if a["lei"] not in self.leis:
                return env({"code": "not_found", "error": True, "message": "LEI record not found in GLEIF database"}, True)
            return env({"lei": a["lei"], "entity": {"legalName": {"name": self.leis[a["lei"]]}, "status": "ACTIVE"}, "registration": {"status": "ISSUED"}})
        if t == "search_entity":
            res = [{"city": "X", "country": c, "legalName": n, "lei": lei, "regStatus": s, "status": "ACTIVE"} for n, c, lei, s in self.search_entity.get(a["query"], [])]
            return env({"count": len(res), "results": res})
        if t == "get_relationships":
            p = self.parent.get(a["lei"])
            if not p:
                return env({"code": "not_found", "error": True, "message": "Relationship lookup failed: LEI record not found in GLEIF database"}, True)
            return env({"lei": a["lei"], "relationships": [{"startNode": {"id": a["lei"]}, "endNode": {"id": p, "type": "LEI"}}], "type": a["type"]})
        if t == "get_reporting_exceptions":
            r = self.exceptions.get(a["lei"])
            if not r:
                return env({"code": "not_found", "error": True, "message": "Failed to fetch reporting exceptions"}, True)
            return env({"lei": a["lei"], "reason": r})
        raise AssertionError(t)


def observe(calls_jsonl: Path, world: World, at="2026-11-14T00:00:00+00:00"):
    """Observation rows for every call in a calls.jsonl, as `verify` would write them."""
    from datetime import datetime

    from mlops.register import calls as C
    rows = []
    for line in calls_jsonl.read_text().splitlines():
        r = Request.from_json(json.loads(line))
        res = world.answer(r.call)
        rows.append({"observation_id": C.canonical({"k": r.call.key, "e": r.entity_id}), "entity_id": r.entity_id, "server": r.call.server,
                     "tool": r.call.tool, "arguments": C.canonical(r.call.args), "result": res,
                     "observed_at": datetime.fromisoformat(at), "disagrees": C.judge(r.call, res, r.expect), "label_source": "tool_run"})
    return rows


def write_observations(rows, path: Path):
    from mlops.register.verify import SCHEMA
    path.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(rows, schema=SCHEMA), path / "obs.parquet")
    return path
