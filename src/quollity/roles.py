"""Identity of a pack or an adapter, and the two in-repository lists of them (decision 39).

A pack is one kind of task; an adapter is one outside engine. Both live in this repository
and this distribution: the lists below are plain tuples, not entry points, and a name maps
to a module that is imported only when asked for, so `quollity --versions` and the base
install never load torch or inspect_ai to say what exists.

`version` is ours, not the engine's. It changes when results recorded under the old value
stop being comparable with results under the new one (a scorer's rule, the task's prompt,
how a log becomes a record). The engine's own version is read from the installed
distribution at the time of asking and reported beside it.
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as dist_version
from typing import Any, Literal, Protocol

AdapterKind = Literal["train", "evaluate", "serve", "measure"]


class PackHooks(Protocol):
    """What the core and the evaluation adapter ask of a pack (decision 40). A pack's hooks module provides
    these as plain functions. *options* is what the command was given (servers, message_limit,
    allow_unadjudicated); a pack reads what it knows and ignores the rest."""

    def environments(self, options: dict[str, Any]) -> list[Any]:
        """Verified tool environments for the v1 record's `tools`; [] for a pack with none. Raise to stop the run."""

    def inspect_task(self, dataset: str, options: dict[str, Any]) -> Any:
        """The Inspect task for a case set. Offered per evaluation adapter; Inspect is the only one (decision 9)."""

    def scorer_identities(self) -> list[Any]:
        """A contract ScorerIdentity for each scorer the task applies."""

    def facet(self, result: Any) -> dict[str, Any] | None:
        """The pack's own part of a version 2 record, from the version 1 record: {"version", "data", "samples":
        {"<sample id>/<epoch>": {...}}}. Optional: a hooks module without it has no facet."""

    def check_case(self, case: Any) -> list[Any]:
        """adjudicate Findings for one case, in the place the core's own per-case checks are reported."""

    def check_set(self, cases: list[Any], registry: bool) -> list[Any]:
        """adjudicate Findings that need the whole set or an outside registry."""


@dataclass(frozen=True)
class Pack:
    name: str  # as written on a run: lower case, hyphens
    version: str
    summary: str
    hooks_module: str  # imported on first use: it may need an extra the base install lacks

    @property
    def ref(self) -> str:
        return f"{self.name}@{self.version}"

    def hooks(self) -> PackHooks:
        return importlib.import_module(self.hooks_module)  # type: ignore[return-value]


@dataclass(frozen=True)
class Adapter:
    name: str
    version: str
    kind: AdapterKind
    engine: str  # distribution name of the outside engine this adapter drives
    summary: str

    @property
    def ref(self) -> str:
        return f"{self.name}@{self.version}"

    def engine_version(self) -> str | None:
        """Installed version of the engine; None when its extra is not installed."""
        try:
            return dist_version(self.engine)
        except PackageNotFoundError:
            return None


# name -> module holding a module-level PACK / ADAPTER. Order is the order listed to a reader.
_PACKS: dict[str, str] = {"mcp-tool-use": "quollity.packs.mcp_tool_use"}
_ADAPTERS: dict[str, str] = {"inspect-ai": "quollity.adapters.inspect_ai"}

DEFAULT_PACK = "mcp-tool-use"  # every run before decision 39 was this pack


def _load(table: dict[str, str], name: str, attr: str, what: str):
    if name not in table:
        raise KeyError(f"unknown {what} {name!r}; known: {', '.join(table)}")
    obj = getattr(importlib.import_module(table[name]), attr)
    if obj.name != name:
        # The run tag is written from the object and looked up by the table's key; the two must be one name.
        raise ValueError(f"{table[name]}.{attr} is named {obj.name!r} but is listed as {name!r}")
    return obj


def pack(name: str = DEFAULT_PACK) -> Pack:
    return _load(_PACKS, name, "PACK", "pack")


def adapter(name: str) -> Adapter:
    return _load(_ADAPTERS, name, "ADAPTER", "adapter")


def packs() -> list[Pack]:
    return [pack(n) for n in _PACKS]


def adapters() -> list[Adapter]:
    return [adapter(n) for n in _ADAPTERS]


def identities() -> dict[str, dict[str, dict[str, str | None]]]:
    """What `quollity --versions` prints: every pack and adapter, with the engine version found."""
    return {
        "packs": {p.name: {"version": p.version} for p in packs()},
        "adapters": {
            a.name: {"version": a.version, "kind": a.kind, "engine": a.engine, "engine_version": a.engine_version()}
            for a in adapters()
        },
    }
