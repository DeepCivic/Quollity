"""Which role each module of ours plays: core, adapter, pack or surface (decision 38).

This is the one place the boundary is written down as data. `docs/boundary.md` explains it
and `tests/test_boundary.py` enforces it, so the picture cannot drift from the code without
a test failing. Nothing here is imported at run time by the commands.

The rule is about import direction, because a core that imports a pack cannot be reused by
a second pack:

    core     may import  core
    adapter  may import  core, adapter
    pack     may import  core, adapter, pack
    surface  may import  anything

`EXCEPTIONS` lists today's crossings by name. It is a to-do list: an entry is removed when
the seam that makes it unnecessary lands, and the test fails on an entry that no longer
crosses, so the list cannot go stale either.
"""

from __future__ import annotations

from typing import Literal

Role = Literal["core", "adapter", "pack", "surface"]

# Longest prefix wins, so a package can have a role and one module in it another.
ROLES: dict[str, Role] = {
    "quollity": "core",  # __init__, cli, boundary, roles, _facade, provenance, tracking, data
    "quollity.packs": "pack",
    "quollity.adapters": "adapter",
    "quollity.ingest": "core",
    "quollity.jobs": "core",  # job spec, the local backend, the run tag
    "quollity.eval": "core",  # contract, cases, compare, annotate, report, adjudicate
    "quollity.eval.run": "adapter",  # evaluate: Inspect AI
    "quollity.eval.record": "adapter",  # Inspect log -> contract
    "quollity.train": "adapter",  # TRL / PEFT, already tool-neutral
    "quollity.quant": "adapter",  # llama.cpp
    "quollity.perf": "adapter",  # GenAI-Perf, energy instruments
    "quollity.eval.tools": "pack",  # mcp-tool-use, as are the five below
    "quollity.eval.scorers": "pack",
    "quollity.eval.generate": "pack",
    "quollity.eval.tasks": "pack",
    "quollity.dataset": "pack",
    "quollity.register": "pack",
    "quollity.surface": "surface",
}

ALLOWED: dict[Role, frozenset[Role]] = {
    "core": frozenset({"core"}),
    "adapter": frozenset({"core", "adapter"}),
    "pack": frozenset({"core", "adapter", "pack"}),
    "surface": frozenset({"core", "adapter", "pack", "surface"}),
}

# (importing module, imported module): why it crosses today and what removes it.
EXCEPTIONS: dict[tuple[str, str], str] = {}


def role_of(module: str) -> Role:
    """Role of *module* by its longest matching prefix in ROLES."""
    parts = module.split(".")
    for n in range(len(parts), 0, -1):
        role = ROLES.get(".".join(parts[:n]))
        if role is not None:
            return role
    raise KeyError(f"{module}: not one of ours")
