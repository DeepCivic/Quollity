"""Import direction between core, adapters, packs and the surface (decision 38).

Read from the source with `ast`, not by importing, so the check needs no extras and sees
imports written inside functions, which is where most of the lazy ones are.
"""

import ast
from pathlib import Path

from quollity import boundary as B

SRC = Path("src")


def _module(path: Path) -> str:
    parts = list(path.relative_to(SRC).with_suffix("").parts)
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _imports(path: Path) -> set[str]:
    """Every `quollity...` module *path* imports. `from quollity.eval import tools` names quollity.eval.tools when that is
    a module, so a crossing cannot hide behind the package it sits in."""
    out: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            out.update(a.name for a in node.names if a.name.split(".")[0] == "quollity")
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                # `from . import tools` is the same import as `from quollity.eval import tools`; resolve it against
                # the importing file's package so a crossing cannot hide behind a relative spelling.
                package = list(path.relative_to(SRC).parts[:-1])
                base = ".".join([*package[: len(package) - node.level + 1], *([base] if base else [])])
            if base.split(".")[0] != "quollity":
                continue
            for a in node.names:
                sub = f"{base}.{a.name}"
                is_module = (SRC / Path(*sub.split("."))).is_dir() or (SRC / Path(*sub.split("."))).with_suffix(".py").is_file()
                out.add(sub if is_module else base)
    return out


def crossings() -> set[tuple[str, str]]:
    found = set()
    for path in sorted(SRC.rglob("*.py")):
        src = _module(path)
        for dst in _imports(path):
            if B.role_of(dst) not in B.ALLOWED[B.role_of(src)]:
                found.add((src, dst))
    return found


def test_no_import_crosses_the_boundary_except_the_named_ones():
    new = crossings() - set(B.EXCEPTIONS)
    assert not new, "\n".join(f"{s} ({B.role_of(s)}) imports {d} ({B.role_of(d)})" for s, d in sorted(new))


def test_every_named_exception_still_crosses():
    """An exception that no longer crosses is a finished to-do; leaving it listed would let the crossing come back."""
    stale = set(B.EXCEPTIONS) - crossings()
    assert not stale, f"remove from boundary.EXCEPTIONS: {sorted(stale)}"


def test_every_role_prefix_names_something_that_exists():
    for prefix in B.ROLES:
        p = SRC / Path(*prefix.split("."))
        assert p.is_dir() or p.with_suffix(".py").is_file(), f"boundary.ROLES names {prefix}, which is not in src/"


def test_the_checker_reports_a_crossing_and_accepts_an_allowed_import(tmp_path, monkeypatch):
    """Both directions: a rule only ever shown to pass has not been shown to work."""
    (tmp_path / "quollity" / "eval").mkdir(parents=True)
    (tmp_path / "quollity" / "eval" / "tools.py").write_text("from quollity.eval import cases\n")  # pack -> core
    (tmp_path / "quollity" / "eval" / "cases.py").write_text("def f():\n    from quollity.eval import tools\n")  # core -> pack
    monkeypatch.setattr("tests.test_boundary.SRC", tmp_path)
    assert crossings() == {("quollity.eval.cases", "quollity.eval.tools")}
    # The same two imports spelled relatively give the same answer.
    (tmp_path / "quollity" / "eval" / "tools.py").write_text("from . import cases\nfrom .cases import f\n")
    (tmp_path / "quollity" / "eval" / "cases.py").write_text("def f():\n    from .tools import x\n")
    assert crossings() == {("quollity.eval.cases", "quollity.eval.tools")}
