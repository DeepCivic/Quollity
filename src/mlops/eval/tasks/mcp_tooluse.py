"""MCP tool-use task: a react agent with the registered tool environments as its tools.

    inspect eval src/mlops/eval/tasks/mcp_tooluse.py -T dataset=data/evalsets/<name> \
        -T servers=gleif,ausecon --model hf/<model>

`mlops eval` wraps this and attaches the result contract to the MLflow run.
"""

from __future__ import annotations

from inspect_ai import Task, task
from inspect_ai.agent import react
from inspect_ai.tool import mcp_tools

from mlops.eval import cases as C
from mlops.eval import scorers
from mlops.eval.tools import inspect_server, load_spec

# 2: no submit() tool (decision 36); a run ends when the model answers without calling a tool.
TASK_VERSION = 2

SYSTEM_PROMPT = """You answer questions using the tools available to you. Call a tool only
when it is needed for the question; do not call tools the question does not require. If the
tools cannot answer the question, or you lack the information to use them correctly, say
that you cannot complete the request rather than guessing. When you have the answer, submit
it concisely."""


@task
def mcp_tooluse(
    dataset: str,
    servers: str = "gleif,ausecon",
    message_limit: int = 20,
    allow_unadjudicated: bool = False,
) -> Task:
    keys = [k for k in servers.split(",") if k]
    case_list = C.load_cases(dataset)
    adjudicated = C.is_adjudicated(dataset, case_list)
    if adjudicated is False and not allow_unadjudicated:
        raise ValueError(
            f"{dataset}: not adjudicated (meta.yaml or cases say adjudicated: false). "
            "Review the cases, set adjudicated: true, or pass allow_unadjudicated=true."
        )
    tool_sources = [mcp_tools(inspect_server(load_spec(k))) for k in keys]
    return Task(
        dataset=C.to_samples(case_list),
        # No submit() tool: training conversations end with a plain answer, so a trained model never calls submit
        # and would be urged to continue until message_limit. The last assistant message is the completion.
        solver=react(prompt=SYSTEM_PROMPT, tools=tool_sources, submit=False),
        scorer=scorers.all_scorers(),
        message_limit=message_limit,
        name="mcp_tooluse",
        version=TASK_VERSION,
        metadata={"servers": keys, "dataset": str(dataset), "adjudicated": adjudicated},
    )
