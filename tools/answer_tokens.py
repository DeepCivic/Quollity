"""Measured token counts of the current assemble answers against two candidate compact formats, with the three target tokenizers.
Run from the repository root: .venv/bin/python tools/answer_tokens.py. Needs network for the SmolLM3 and Phi-4-mini tokenizers
and the local Llama copy in runs/models. The candidates carry the registration fields and the screening verdict and matches only:
they drop the match conflicts, confidence basis and sanction text the prose answer has, so their counts are a lower bound."""
import json, sys, statistics as st
from pathlib import Path
from transformers import AutoTokenizer
from quollity.dataset import build as B

D = Path("data/datasets/assemble-v1")
obs = B.Observations.load(str(D / "observations"))
frames = [json.loads(l) for l in (D / "frames.jsonl").read_text().splitlines()]
TOK = {"smollm3": "HuggingFaceTB/SmolLM3-3B", "phi4mini": "microsoft/Phi-4-mini-instruct", "llama32": "runs/models/Llama-3.2-3B-Instruct"}
toks = {k: AutoTokenizer.from_pretrained(v) for k, v in TOK.items()}


def scr(rec):
    s = rec["screening"]
    out = {"overall": s["overall"], "dfat": s.get("dfat"), "abf": s.get("abf")}
    for k in ("dfat", "abf"):
        if s.get(f"{k}_matches"):
            out[f"{k}_matches"] = [[m["record_id"], m["confidence"], m["name"]] for m in s[f"{k}_matches"]]
    return out


def cand_json(r):
    reg = None
    if r.get("registered"):
        reg = {"abn": r["abn"], "name": r["name"], "status": r["status"], "since": r.get("status_from"), "type": r["entity_type_code"],
               "acn": r["acn"], "gst": r["gst_registered"], "state": r["state"], "postcode": r["postcode"]}
    elif r.get("registered") is False:
        reg = {"found": False}
    s = scr(r)
    s["review"] = s["overall"] == "potential_match"
    if s["overall"] == "no_match":
        s["clears"] = False
    return json.dumps({"reg": reg, "screen": s}, separators=(",", ":"), ensure_ascii=False)


def cand_lines(r):
    L = []
    if r.get("registered"):
        L.append(f"abn: {r['abn']}\nname: {r['name']}\nstatus: {r['status']} since {r.get('status_from')}\ntype: {r['entity_type_code']}\n"
                 f"acn: {r['acn'] or '-'}\ngst: {'yes' if r['gst_registered'] else 'no'}\nloc: {r['state']} {r['postcode']}")
    elif r.get("registered") is False:
        L.append("abr: not found")
    s = scr(r)
    L.append(f"screen: {s['overall']}" + (" (for human review)" if s["overall"] == "potential_match" else " (does not clear subject)" if s["overall"] == "no_match" else ""))
    for k in ("dfat", "abf"):
        for m in s.get(f"{k}_matches", []):
            L.append(f"{k}: {m[0]} {m[1]} {m[2]}")
    return "\n".join(L)


rows = []
for f in frames:
    ok, _ = B.confirmed(f, obs)
    if not ok:
        continue
    t = B.trajectory(f, obs)
    if isinstance(t, B.Skip) or not t.record or "screening" not in t.record:
        continue
    rows.append((t.answer, t.record))
print("records with screening:", len(rows))
cands = {"current prose": lambda a, r: a, "min JSON": lambda a, r: cand_json(r), "key: value": lambda a, r: cand_lines(r)}
for tk, tok in toks.items():
    print(tk)
    for name, fn in cands.items():
        n = [len(tok(fn(a, r), add_special_tokens=False)["input_ids"]) for a, r in rows]
        print(f"  {name:14} total {sum(n):>7}  mean {st.mean(n):6.1f}  median {st.median(n):6.1f}  max {max(n)}")
print(rows[0][0]); print(cand_json(rows[0][1])); print(cand_lines(rows[0][1]))
