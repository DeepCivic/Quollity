"""``quollity`` command line. Subcommands are registered by the module that implements them.

Each subcommand module exposes ``register(subparsers)`` so this file never imports torch,
transformers or inspect_ai at startup: the base install (DVC + MLflow) must keep working
without the ``train`` or ``eval`` extras.
"""

from __future__ import annotations

import argparse
import importlib
import json
import sys

import quollity

# (subcommand, module) pairs. The module is imported only when its subcommand is used.
_SUBCOMMANDS: tuple[tuple[str, str], ...] = (
    ("train", "quollity.train.sft"),
    ("tools", "quollity.eval.tools"),
    ("eval", "quollity.eval.run"),
    ("generate", "quollity.eval.generate"),
    ("merge", "quollity.train.merge"),
    ("compare", "quollity.eval.compare"),
    ("adjudicate", "quollity.eval.adjudicate"),
    ("quantise", "quollity.quant.quantise"),
    ("serve", "quollity.quant.serve"),
    ("perf", "quollity.perf.bench"),
    ("energy", "quollity.perf.energy"),
    ("annotate", "quollity.eval.annotate"),
    ("report", "quollity.eval.report"),
    ("surface", "quollity.surface.serve"),
    ("ingest", "quollity.ingest.cli"),
    ("connect", "quollity.connections"),
    ("team", "quollity.team"),
    ("job", "quollity.jobs.cli"),
    ("register", "quollity.register.verify"),
    ("dataset", "quollity.dataset.cli"),
    ("data", "quollity.datasets"),
    ("bundle", "quollity.bundle"),
    ("notebook", "quollity.notebook"),
)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="quollity", description=__doc__.splitlines()[0])
    parser.add_argument(
        "--versions", action="store_true", help="print bundled package versions and exit"
    )
    subparsers = parser.add_subparsers(dest="command")
    for name, module in _SUBCOMMANDS:
        mod = importlib.import_module(module)
        getattr(mod, "register_cli", getattr(mod, "register", None))(subparsers, name)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.versions or args.command is None:
        from quollity import roles

        print(json.dumps({"versions": quollity.versions(), "upstream": quollity.UPSTREAM, **roles.identities()}, indent=2))
        return 0
    # Subcommands return an id or path for scripting; only an int is an exit status.
    rc = args.func(args)
    return rc if isinstance(rc, int) else 0


if __name__ == "__main__":
    sys.exit(main())
