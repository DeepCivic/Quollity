"""`quollity dataset audit`: prove that nothing crosses between the training and evaluation sets.

Four checks come from the plan (docs/dataset-building.md, "Splitting without leakage"); two more
read the emitted files themselves instead of trusting the split that was meant to produce them.
A check with nothing to look at reports *not applicable*, not *passed*.
"""

from __future__ import annotations

import collections
import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from quollity.dataset.split import _IDENT, identifier_values

NEAR_DUPLICATE = 0.8
_HASHES, _BANDS = 64, 16


@dataclass
class Check:
    name: str
    status: str  # pass | fail | n/a
    detail: str


def _read(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.is_file() else []


def _shingles(name: str, k: int = 4) -> set[str]:
    s = f"  {name}  "
    return {s[i:i + k] for i in range(len(s) - k + 1)}


def _minhash(shingles: set[str]) -> list[int]:
    return [min(int.from_bytes(hashlib.blake2b(f"{i}:{s}".encode(), digest_size=8).digest(), "big") for s in shingles) for i in range(_HASHES)]


def near_duplicates(train: dict[str, str], evals: dict[str, str], threshold: float = NEAR_DUPLICATE) -> list[tuple[str, str, float]]:
    """Cross-split pairs of names whose character 4-gram sets overlap by at least *threshold*.

    MinHash with 16 bands of 4 proposes candidates (a pair at Jaccard 0.8 is proposed with probability
    above 0.999); the exact Jaccard then decides, because a 64-hash estimate is too noisy to threshold on."""
    named = {k: v for k, v in {**{f"t:{a}": b for a, b in train.items()}, **{f"e:{a}": b for a, b in evals.items()}}.items() if v}
    sets = {k: _shingles(v) for k, v in named.items()}
    sigs = {k: _minhash(s) for k, s in sets.items()}
    buckets: dict[tuple[int, tuple[int, ...]], list[str]] = collections.defaultdict(list)
    for k, sig in sigs.items():
        for b in range(_BANDS):
            buckets[(b, tuple(sig[b * 4:(b + 1) * 4]))].append(k)
    pairs = set()
    for ks in buckets.values():
        ts, es = [k for k in ks if k[0] == "t"], [k for k in ks if k[0] == "e"]
        pairs |= {(t, e) for t in ts for e in es}
    out = []
    for t, e in sorted(pairs):
        jac = len(sets[t] & sets[e]) / len(sets[t] | sets[e])
        if jac >= threshold:
            out.append((t[2:], e[2:], round(jac, 3)))
    return out


def audit(out: Path) -> list[Check]:
    frames = {f["frame_id"]: f for f in _read(out / "frames.jsonl")}
    cases, train = _read(out / "cases.jsonl"), _read(out / "train.jsonl")
    side = {"train": [frames[c["frame_id"]] for c in train if c["frame_id"] in frames],
            "eval": [frames[c["id"]] for c in cases if c["id"] in frames]}
    checks: list[Check] = []

    unknown = [c.get("frame_id", c.get("id")) for c in train + cases if c.get("frame_id", c.get("id")) not in frames]
    both = {f["frame_id"] for f in side["train"]} & {f["frame_id"] for f in side["eval"]}
    splits = json.loads((out / "splits.json").read_text()) if (out / "splits.json").is_file() else {}
    wrong = [f["frame_id"] for s in ("train", "eval") for f in side[s] if splits.get(f["frame_id"]) != s]
    bad = unknown or sorted(both) or wrong
    checks.append(Check("split integrity", "fail" if bad else "pass",
                        f"unknown {len(unknown)}, in both {len(both)}, in the wrong split {len(wrong)}" if bad
                        else f"{len(side['train'])} train and {len(side['eval'])} eval frames, each in its own split only"))
    if not side["train"] or not side["eval"]:
        reason = "no training conversations" if not side["train"] else "no evaluation cases"
        checks += [Check(n, "n/a", reason) for n in ("identifier shared across splits", "name shared across splits",
                                                    "near-duplicate input across splits", "evaluation identifier inside a training conversation")]
    else:
        ids = {s: set().union(*(identifier_values(f) | {t for t in f["tokens"]} for f in side[s])) for s in side}
        shared = sorted(ids["train"] & ids["eval"])
        checks.append(Check("identifier shared across splits", "fail" if shared else "pass",
                            f"{len(shared)} shared, e.g. {shared[:3]}" if shared else f"{len(ids['train'])} train and {len(ids['eval'])} eval identifiers, none shared"))
        names = {s: set().union(*(set(f["names"]) for f in side[s])) for s in side}
        shared_n = sorted(names["train"] & names["eval"])
        checks.append(Check("name shared across splits", "fail" if shared_n else "pass",
                            f"{len(shared_n)} shared, e.g. {shared_n[:3]}" if shared_n else f"{len(names['train'])} train and {len(names['eval'])} eval names, none shared"))
        dups = near_duplicates({f["frame_id"]: " ".join(f["names"]) for f in side["train"]},
                               {f["frame_id"]: " ".join(f["names"]) for f in side["eval"]})
        checks.append(Check("near-duplicate input across splits", "fail" if dups else "pass",
                            f"{len(dups)} pairs, e.g. {dups[:2]}" if dups else f"no pair of names reaches {NEAR_DUPLICATE} (MinHash on character 4-grams)"))
        eval_ids = set().union(*(identifier_values(f) for f in side["eval"]))
        hits = []
        for c in train:
            text = "\n".join(m["content"] for m in c["messages"]) + json.dumps([m.get("tool_calls") for m in c["messages"]])
            found = set(_IDENT.findall(text.upper() + "\n" + re.sub(r"(?<=\d) (?=\d)", "", text))) & eval_ids
            if found:
                hits.append((c["frame_id"], sorted(found)[0]))
        checks.append(Check("evaluation identifier inside a training conversation", "fail" if hits else "pass",
                            f"{len(hits)} conversations, e.g. {hits[:2]}" if hits else f"{len(train)} conversations scanned, including tool results"))
    ausecon = [f for f in frames.values() if "ausecon" in f["servers"]]
    checks.append(Check("template-region pair shared across splits", "n/a" if not ausecon else "fail",
                        "no ausecon frames (the question bank is not part of this derivation)" if not ausecon else "not implemented for ausecon"))
    return checks
