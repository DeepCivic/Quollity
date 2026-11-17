"""The `mcp-tool-use` pack: a model calling tools on pinned MCP servers.

A façade (treatment 3 of docs/plugin-core-brief.md): the code is where it always was and
this package names it by role. Import by role in new code; the old paths keep working.

    from mlops.packs import mcp_tool_use as pack
    pack.scorers.all_scorers()        # mlops.eval.scorers
"""

from mlops._facade import lazy
from mlops.roles import Pack

PACK = Pack(
    name="mcp-tool-use",
    # 1: the pack as it stood when it was named (scorers at "1", task version 2, decision 36).
    # 2: adds the field_accuracy scorer (decision 46).
    version="2",
    summary="tool selection, argument construction, task completion and abstention on pinned MCP servers",
    hooks_module="mlops.packs.mcp_tool_use.hooks",
)

EXPORTS = {
    "tools": "mlops.eval.tools",  # server specs, registry, discovery
    "scorers": "mlops.eval.scorers",
    "generate": "mlops.eval.generate",  # drafting cases from the tool list
    "task": "mlops.eval.tasks.mcp_tooluse",
    "dataset": "mlops.dataset",  # the assemble-v1 builders
    "register": "mlops.register",  # the entity register the cases are checked against
}

__getattr__, __dir__ = lazy(__name__, EXPORTS)
