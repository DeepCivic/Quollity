"""What the `mcp-tool-use` pack answers when the core or an adapter asks (`roles.PackHooks`).

Each function is the pack's side of a seam (decision 40): code that used to sit in the
evaluation adapter or in `adjudicate check` and reached into the pack's modules. The
behaviour is the same; only who owns it changed.
"""

from __future__ import annotations

from typing import Any

from quollity.eval import cases as C
from quollity.eval import scorers, tools
from quollity.eval.adjudicate import Finding
from quollity.eval.contract import ScorerIdentity, ToolEnvironment


def _keys(options: dict[str, Any]) -> list[str]:
    return [k for k in str(options.get("servers") or "").split(",") if k]


def environments(options: dict[str, Any]) -> list[ToolEnvironment]:
    """Each server's live tool list must match what is registered; the record cites the registry."""
    from mlflow.exceptions import MlflowException
    from mlflow.genai import mcp_servers as reg

    envs = []
    for key in _keys(options):
        spec = tools.load_spec(key)
        live = tools.discover(spec)
        digest = tools.schema_digest(live)
        try:
            registered = reg.get_mcp_server_version(spec.name, spec.version)
        except MlflowException as e:
            raise RuntimeError(f"{key}: {spec.name} {spec.version} is not registered; run `quollity tools register {key}`") from e
        stored = (registered.tags or {}).get(tools.TAG_DIGEST)
        if stored != digest:
            raise RuntimeError(
                f"{key}: live tool schema digest {digest[:16]} differs from registered {str(stored)[:16]}; "
                f"bump the version in tools/mcp/{key}.yaml and register it"
            )
        envs.append(tools.environment(spec, live))
    return envs


def inspect_task(dataset: str, options: dict[str, Any]) -> Any:
    from quollity.eval.tasks.mcp_tooluse import mcp_tooluse

    return mcp_tooluse(
        dataset=dataset, servers=str(options.get("servers") or ""), message_limit=int(options.get("message_limit", 20)),
        allow_unadjudicated=bool(options.get("allow_unadjudicated", False)),
    )


def scorer_identities() -> list[ScorerIdentity]:
    return [ScorerIdentity(name=n, version=v, dimension=scorers.DIMENSIONS[n]) for n, v in scorers.VERSIONS.items()]


FACET_VERSION = "1"  # tools, dimensions; per sample: failure, tool_calls


def facet(result: Any) -> dict[str, Any]:
    """What version 1 of the contract said that only this pack understands, kept for version 2 (decision 41)."""
    from quollity.eval.contract_v2 import sample_key

    return {
        "version": FACET_VERSION,
        "data": {
            "tools": [t.model_dump(mode="json") for t in result.tools],
            "dimensions": {s.name: s.dimension for s in result.scorers},
        },
        "samples": {
            sample_key(s.sample_id, s.epoch): {"failure": s.failure.value, "tool_calls": s.tool_calls} for s in result.samples
        },
    }


def check_case(case: C.Case) -> list[Finding]:
    known = set(tools.all_keys())
    return [
        Finding("error", "unknown_server", f"server {s!r} has no spec in tools/mcp/", case.id)
        for s in case.servers if s not in known
    ]


def _registered_tools(keys: list[str]) -> dict[str, dict[str, dict[str, Any]]] | None:
    """{server key: {tool name: input_schema}} from MLflow's registry; None if unreachable."""
    try:
        from mlflow.genai import mcp_servers as reg

        from quollity import tracking

        tracking.configure()
        out: dict[str, dict[str, dict[str, Any]]] = {}
        for key in keys:
            spec = tools.load_spec(key)
            version = reg.get_mcp_server_version(spec.name, spec.version)
            out[key] = {}
            for t in version.tools or []:
                d = t.to_dict() if hasattr(t, "to_dict") else dict(t)
                out[key][d["name"]] = d.get("input_schema") or {}
        return out
    except Exception:  # noqa: BLE001 - the registry is optional for this check
        return None


def check_set(cases: list[C.Case], registry: bool) -> list[Finding]:
    """Tool and argument names against what each case's servers advertise in the registry."""
    findings: list[Finding] = []
    used = sorted({s for c in cases for s in c.servers})
    reg = _registered_tools(used) if registry and used else None
    if registry and used and reg is None:
        findings.append(Finding("warn", "registry", "could not read the MLflow MCP registry; tool names not checked"))
    for c in cases if reg else []:
        if not c.servers:
            continue
        available: dict[str, dict[str, Any]] = {}
        for s in c.servers:
            available.update(reg.get(s, {}))
        e = c.expected
        for t in [*e.tools, *e.forbidden_tools, *(e.allowed_tools or []), *e.arguments]:
            if t not in available:
                findings.append(Finding("error", "unknown_tool", f"tool {t!r} is not advertised by {c.servers}", c.id))
        for t, args in e.arguments.items():
            props = (available.get(t) or {}).get("properties") or {}
            for a in args:
                if props and a not in props:
                    findings.append(Finding("error", "unknown_argument", f"{t} has no argument {a!r} (has {sorted(props)})", c.id))
    return findings
