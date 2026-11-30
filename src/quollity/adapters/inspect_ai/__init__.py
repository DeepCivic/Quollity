"""The Inspect AI evaluation adapter (decision 6): run a task, turn its log into the record.

A façade, like `quollity.packs.mcp_tool_use`: the code has not moved.
"""

from quollity._facade import lazy
from quollity.roles import Adapter

ADAPTER = Adapter(
    name="inspect-ai",
    # 1: the adapter as it stood when it was named (record.build, record.attach).
    version="1",
    kind="evaluate",
    engine="inspect-ai",
    summary="runs a pack's task with Inspect AI and writes the result contract onto the MLflow run",
)

EXPORTS = {"run": "quollity.eval.run", "record": "quollity.eval.record"}

__getattr__, __dir__ = lazy(__name__, EXPORTS)
