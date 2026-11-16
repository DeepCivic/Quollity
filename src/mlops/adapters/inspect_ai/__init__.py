"""The Inspect AI evaluation adapter (decision 6): run a task, turn its log into the record.

A façade, like `mlops.packs.mcp_tool_use`: the code has not moved.
"""

from mlops._facade import lazy
from mlops.roles import Adapter

ADAPTER = Adapter(
    name="inspect-ai",
    # 1: the adapter as it stood when it was named (record.build, record.attach).
    version="1",
    kind="evaluate",
    engine="inspect-ai",
    summary="runs a pack's task with Inspect AI and writes the result contract onto the MLflow run",
)

EXPORTS = {"run": "mlops.eval.run", "record": "mlops.eval.record"}

__getattr__, __dir__ = lazy(__name__, EXPORTS)
