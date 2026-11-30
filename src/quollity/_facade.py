"""Lazy re-export, for the pack and adapter packages that name code which has not moved.

A façade must not import what it re-exports until asked: `quollity --versions` loads every
pack and adapter module to read its identity, on an install that may not have the extras.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable
from types import ModuleType


def lazy(owner: str, exports: dict[str, str]) -> tuple[Callable[[str], ModuleType], Callable[[], list[str]]]:
    """(`__getattr__`, `__dir__`) for module *owner*, resolving each name in *exports* to its module on first use."""

    def __getattr__(name: str) -> ModuleType:
        if name not in exports:
            raise AttributeError(f"module {owner!r} has no attribute {name!r}")
        return importlib.import_module(exports[name])

    def __dir__() -> list[str]:
        return sorted(exports)

    return __getattr__, __dir__
