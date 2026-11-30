"""Split frames by family, then write evaluation cases and training conversations.

The unit that is never divided is a *component*: frames that share any stated identifier (own, parent
or the number a failing row was mutated from) or any normalised name. An Australian subsidiary and
its foreign parent are one component when the register states the link, and a failing row (an ABN
with two digits swapped) is in the component of the real entity it was made from. This is a lookup
over stated identifiers, not entity resolution (decision 26).

Allocation is deterministic and stratified: components are visited in hash order and each stratum
(task, kind) gets its eval share as it goes, so a small stratum is not left empty by chance.
"""

from __future__ import annotations

import collections
import hashlib
import json
import re
from pathlib import Path
from typing import Any

import yaml

from quollity.dataset import build as B
from quollity.dataset.frames import TEMPLATES_VERSION, digest, pick

# A stratum below either count is listed as thin in meta.yaml: too few rows to teach it, or too few cases to score it.
THIN_TRAIN, THIN_EVAL = 20, 5
_IDENT = re.compile(r"\b[A-Z0-9]{20}\b|\b\d{9,11}\b")


class _UF:
    def __init__(self) -> None:
        self.p: dict[str, str] = {}

    def find(self, x: str) -> str:
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a: str, b: str) -> None:
        self.p[self.find(a)] = self.find(b)


def components(frames: list[dict[str, Any]]) -> dict[str, str]:
    """frame_id -> component id (the smallest frame id in it, so it is stable)."""
    uf = _UF()
    for f in frames:
        uf.find(f"frame:{f['frame_id']}")
        for t in [*f["tokens"], *(f"name:{n}" for n in f["names"])]:
            uf.union(f"frame:{f['frame_id']}", f"tok:{t}")
    groups: dict[str, list[str]] = collections.defaultdict(list)
    for f in frames:
        groups[uf.find(f"frame:{f['frame_id']}")].append(f["frame_id"])
    return {fid: min(ids) for ids in groups.values() for fid in ids}


def assign(frames: list[dict[str, Any]], eval_fraction: float, seed: int) -> dict[str, str]:
    comp = components(frames)
    by_comp: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    for f in frames:
        by_comp[comp[f["frame_id"]]].append(f)
    seen: collections.Counter = collections.Counter()
    taken: collections.Counter = collections.Counter()
    out: dict[str, str] = {}
    for cid in sorted(by_comp, key=lambda c: digest(seed, c)):
        members = sorted(by_comp[cid], key=lambda f: f["frame_id"])
        stratum = (members[0]["task"], members[0]["kind"])
        seen[stratum] += 1
        to_eval = taken[stratum] < round(eval_fraction * seen[stratum])
        taken[stratum] += to_eval
        for f in members:
            out[f["frame_id"]] = "eval" if to_eval else "train"
    return out


def identifier_values(frame: dict[str, Any]) -> set[str]:
    """Identifier strings a frame touches, as they would appear in text (digits only for ABN/ACN)."""
    vals = set()
    for t in frame["tokens"]:
        scheme, _, v = t.partition(":")
        if scheme in ("abn", "acn", "lei") and len(v) >= 9:
            vals.add(v.upper())
    return vals


def system_for(frame_id: str, split: str, prompts: dict[str, list[dict[str, Any]]] | None, seed: int) -> dict[str, Any] | None:
    """The pool prompt a row is shown, by hash: a training row from the train prompts, a case only from the eval ones."""
    if not prompts:
        return None
    pool = prompts["train" if split == "train" else "eval"]
    r = pool[pick(pool, frame_id, seed, "system_prompt")]
    return {"id": r["id"], "text": r["text"]}


def emit(frames: list[dict[str, Any]], split: dict[str, str], obs: B.Observations, schemas_dir: str | Path,
         allow_unconfirmed: bool, prompts: dict[str, list[dict[str, Any]]] | None = None, seed: int = 0) -> dict[str, Any]:
    cases, train, held = [], [], []
    seen: dict[str, collections.Counter] = {"train": collections.Counter(), "eval": collections.Counter()}
    by_server_tools: dict[tuple[str, ...], list[dict[str, Any]]] = {}
    eval_ids: set[str] = set()
    for f in frames:
        if split[f["frame_id"]] == "eval":
            eval_ids |= identifier_values(f)
    for f in frames:
        which = split[f["frame_id"]]
        ok, why = B.confirmed(f, obs)
        traj = B.trajectory(f, obs) if ok else B.Skip(why)
        system = system_for(f["frame_id"], which, prompts, seed)
        if which == "eval":
            if isinstance(traj, B.Trajectory):
                cases.append(B.case(f, traj.expected, True, traj, system))
                seen["eval"].update(_strata(f, traj))
            elif allow_unconfirmed and traj.reason.startswith("no observation") and B.static_expected(f):
                cases.append(B.case(f, B.static_expected(f), False, None, system))
            else:
                held.append({"frame_id": f["frame_id"], "split": which, "reason": traj.reason})
            continue
        if isinstance(traj, B.Skip):
            held.append({"frame_id": f["frame_id"], "split": which, "reason": traj.reason})
            continue
        tools = by_server_tools.setdefault(tuple(f["servers"]), B.tool_definitions(f["servers"], schemas_dir))
        conv = B.conversation(f, traj, tools, system)
        text = "\n".join(m["content"] for m in conv["messages"]) + json.dumps([m.get("tool_calls") for m in conv["messages"]])
        # An ABN is often written "51 824 753 556": squash digit groups so that form is found too.
        leaked = set(_IDENT.findall(text.upper() + "\n" + re.sub(r"(?<=\d) (?=\d)", "", text))) & eval_ids
        if leaked:
            held.append({"frame_id": f["frame_id"], "split": which, "reason": f"the conversation contains an evaluation entity's identifier ({sorted(leaked)[0]})"})
            continue
        train.append(conv)
        seen["train"].update(_strata(f, traj))
    return {"cases": cases, "train": train, "held": held, "strata": seen}


def _strata(frame: dict[str, Any], traj: B.Trajectory) -> list[str]:
    out = [f"{frame['task']}/polarity/{traj.polarity}"]
    if frame["task"] == "assemble":
        from quollity.dataset import assemble  # assemble builds on build, which split imports

        out += [f"assemble/answer/{k}" for k in assemble.answer_features(traj.answer)]
    return out


def thin_strata(seen: dict[str, collections.Counter]) -> dict[str, dict[str, int]]:
    """Every polarity or answer feature with fewer than THIN_TRAIN training rows or THIN_EVAL cases, with both counts."""
    keys = sorted(set(seen["train"]) | set(seen["eval"]))
    if any(k.startswith("assemble/") for k in keys):
        keys = sorted(set(keys) | {f"assemble/answer/{k}" for k in _assemble_features()})
    return {k: {"train": seen["train"][k], "eval": seen["eval"][k]} for k in keys
            if seen["train"][k] < THIN_TRAIN or seen["eval"][k] < THIN_EVAL}


def _assemble_features() -> list[str]:
    from quollity.dataset import assemble

    return list(assemble.FEATURES)


def write(out: Path, frames: list[dict[str, Any]], split: dict[str, str], result: dict[str, Any], obs: B.Observations,
          schemas_dir: str | Path, eval_fraction: float, seed: int, allow_unconfirmed: bool,
          prompts_meta: dict[str, Any] | None = None) -> dict[str, Any]:
    def dump(name: str, rows: list[dict[str, Any]]) -> None:
        (out / name).write_text("".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows))

    dump("cases.jsonl", result["cases"])
    dump("train.jsonl", result["train"])
    dump("held_back.jsonl", result["held"])
    (out / "splits.json").write_text(json.dumps(split, indent=1, sort_keys=True) + "\n")
    strata = collections.Counter(f"{s}/{f['task']}/{f['kind']}" for f in frames for s in [split[f["frame_id"]]])
    schema_digest = hashlib.sha256(b"".join(p.read_bytes() for p in sorted(Path(schemas_dir).glob("*.json")))).hexdigest()
    meta = {
        "name": out.name, "adjudicated": False, "seed": seed, "eval_fraction": eval_fraction, "templates_version": TEMPLATES_VERSION,
        "allow_unconfirmed": allow_unconfirmed, "tool_schemas_sha256": schema_digest, "observations_used": len(obs),
        "frames": len(frames), "cases": len(result["cases"]), "train_conversations": len(result["train"]),
        "cases_confirmed_by_tool": sum(c["metadata"]["confirmed_by_tool"] for c in result["cases"]),
        "held_back": dict(collections.Counter(h["reason"].split(" (")[0] for h in result["held"])),
        "frames_by_split_task_kind": dict(sorted(strata.items())),
        **({"system_prompts": {**prompts_meta,
                               "train_rows_by_prompt": dict(sorted(collections.Counter(r["system_prompt_id"] for r in result["train"]).items())),
                               "cases_by_prompt": dict(sorted(collections.Counter(c["metadata"]["system_prompt_id"] for c in result["cases"]).items()))}}
           if prompts_meta else {}),
        "thin_strata": {"rule": f"fewer than {THIN_TRAIN} training rows or {THIN_EVAL} cases", **thin_strata(result["strata"])}
        if result.get("strata") else {},
        "notes": ["Draft: nothing here was read by a person; `quollity eval` refuses it until adjudicated (decision 8).",
                  "Scores on this set are provisional until its cases are adjudicated.",
                  "Training conversations contain real tool results, which may include personal information the register keeps (decision 29)."],
    }
    (out / "meta.yaml").write_text(yaml.safe_dump(meta, sort_keys=False, width=100))
    return meta
