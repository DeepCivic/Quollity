"""``mlops`` command line. Subcommands are registered by the module that implements them.

Each subcommand module exposes ``register(subparsers)`` so this file never imports torch,
transformers or inspect_ai at startup: the base install (DVC + MLflow) must keep working
without the ``train`` or ``eval`` extras.
"""

from __future__ import annotations

import argparse
import importlib
import json
import sys

import mlops

# (subcommand, module) pairs. The module is imported only when its subcommand is used.
_SUBCOMMANDS: tuple[tuple[str, str], ...] = (
    ("train", "mlops.train.sft"),
    ("tools", "mlops.eval.tools"),
    ("eval", "mlops.eval.run"),
    ("generate", "mlops.eval.generate"),
    ("merge", "mlops.train.merge"),
    ("compare", "mlops.eval.compare"),
    ("adjudicate", "mlops.eval.adjudicate"),
    ("quantise", "mlops.quant.quantise"),
    ("serve", "mlops.quant.serve"),
    ("perf", "mlops.perf.bench"),
    ("energy", "mlops.perf.energy"),
    ("annotate", "mlops.eval.annotate"),
    ("report", "mlops.eval.report"),
    ("surface", "mlops.surface.serve"),
    ("ingest", "mlops.ingest.cli"),
    ("connect", "mlops.connections"),
    ("team", "mlops.team"),
    ("job", "mlops.jobs.cli"),
    ("register", "mlops.register.verify"),
    ("dataset", "mlops.dataset.cli"),
    ("bundle", "mlops.bundle"),
)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mlops", description=__doc__.splitlines()[0])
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
        from mlops import roles

        print(json.dumps({"versions": mlops.versions(), "upstream": mlops.UPSTREAM, **roles.identities()}, indent=2))
        return 0
    # Subcommands return an id or path for scripting; only an int is an exit status.
    rc = args.func(args)
    return rc if isinstance(rc, int) else 0


if __name__ == "__main__":
    sys.exit(main())
