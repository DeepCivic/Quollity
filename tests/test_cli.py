"""`quollity` must start on a base install, without the train or eval extras (R14).

The test environment usually has both extras, so the base install is approximated by blocking
every package the two extras name, in a fresh interpreter so nothing already imported leaks in.
"""

import re
import subprocess
import sys
import tomllib
from pathlib import Path

# Read from pyproject.toml rather than listed here, so a package added to either extra is
# blocked too. Each extra's distribution name maps to its import name by `-` -> `_`; true of
# every entry today, and a new one that breaks the rule shows up as an import the block missed.
_EXTRAS = tomllib.loads(Path("pyproject.toml").read_text())["project"]["optional-dependencies"]
BLOCKED = sorted({re.split(r"[=<>!~\[ ;]", d, maxsplit=1)[0].replace("-", "_") for x in ("train", "eval") for d in _EXTRAS[x]})

# sys.modules[name] = None makes `import name` (and any submodule) raise ImportError.
_PROBE = """
import sys
for name in {blocked!r}:
    sys.modules[name] = None
from quollity import cli
cli._build_parser()
"""


def test_extras_are_read():
    assert {"torch", "inspect_ai"} <= set(BLOCKED)


def test_parser_builds_without_train_or_eval_extras():
    code = _PROBE.format(blocked=BLOCKED)
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr


def test_probe_catches_a_top_level_extra_import():
    """The block has to bite, or the test above passes for the wrong reason."""
    code = "import sys\nsys.modules['inspect_ai'] = None\nimport quollity.eval.record\n"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert done.returncode != 0 and "inspect_ai" in done.stderr
