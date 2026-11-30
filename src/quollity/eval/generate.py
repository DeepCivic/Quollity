"""`quollity generate`: draft a case set from an owner-supplied prompt and the registered tools.

The prompt is an input, never embedded here (decision 8). The model sees the prompt, the
tool definitions of the chosen servers as registered in MLflow, and the case JSON schema,
and must answer with one JSON case per line. Every written case is adjudicated: false and
meta.yaml records the generator, the prompt's hash and the tool schema digests, so the set
is DVC-trackable and the evaluation command will refuse it until someone has read it.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import re
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from quollity.eval import cases as C
from quollity.eval import tools

INSTRUCTIONS = """Respond with exactly one JSON object per line and nothing else: no prose,
no code fences, no numbering. Each object must validate against the case schema below. Use
only tool names that appear in the tool definitions. Give every case a unique id. Produce
{n} cases."""


def _registered_tools(keys: list[str]) -> tuple[dict[str, list[dict[str, Any]]], dict[str, str]]:
    from mlflow.genai import mcp_servers as reg

    defs: dict[str, list[dict[str, Any]]] = {}
    digests: dict[str, str] = {}
    for key in keys:
        spec = tools.load_spec(key)
        version = reg.get_mcp_server_version(spec.name, spec.version)
        defs[key] = [t.to_dict() if hasattr(t, "to_dict") else dict(t) for t in (version.tools or [])]
        digests[key] = (version.tags or {}).get(tools.TAG_DIGEST, "")
    return defs, digests


def build_messages(prompt: str, tool_defs: dict[str, list[dict[str, Any]]], n: int) -> str:
    return "\n\n".join(
        [
            prompt.strip(),
            "TOOL DEFINITIONS (JSON):\n" + json.dumps(tool_defs, indent=1),
            "CASE SCHEMA (JSON Schema):\n" + json.dumps(C.Case.model_json_schema(), indent=1),
            INSTRUCTIONS.format(n=n),
        ]
    )


_FENCE = re.compile(r"^```(?:json|jsonl)?\s*$|^```\s*$", re.MULTILINE)


def parse_cases(text: str) -> tuple[list[C.Case], list[tuple[int, str]]]:
    """JSON objects, one per line; fences tolerated. Returns (valid, [(line, reason)])."""
    valid: list[C.Case] = []
    rejected: list[tuple[int, str]] = []
    seen: set[str] = set()
    for n, line in enumerate(_FENCE.sub("", text).splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            case = C.Case.model_validate(json.loads(line))
        except Exception as e:  # noqa: BLE001 - every bad line is reported, none is fatal
            rejected.append((n, str(e).splitlines()[0][:200]))
            continue
        if case.id in seen:
            rejected.append((n, f"duplicate id {case.id}"))
            continue
        seen.add(case.id)
        case.adjudicated = False
        valid.append(case)
    return valid, rejected


async def _generate(model: str, content: str, model_args: dict[str, Any]) -> str:
    from inspect_ai.model import get_model

    m = get_model(model, **model_args)
    out = await m.generate(content)
    return out.completion


def generate(
    *, prompt_file: str, servers: str, out: str, model: str, n: int = 20,
    model_args: dict[str, Any] | None = None, force: bool = False,
) -> Path:
    from quollity import tracking

    tracking.configure()
    out_dir = Path(out)
    if out_dir.exists() and any(out_dir.iterdir()) and not force:
        raise FileExistsError(f"{out_dir} is not empty; pass --force to overwrite")
    keys = [k for k in servers.split(",") if k]
    prompt = Path(prompt_file).read_text()
    tool_defs, digests = _registered_tools(keys)
    text = asyncio.run(_generate(model, build_messages(prompt, tool_defs, n), model_args or {}))
    valid, rejected = parse_cases(text)

    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / C.CASES_FILE).open("w") as f:
        for case in valid:
            f.write(json.dumps(case.model_dump(exclude_none=True), ensure_ascii=False) + "\n")
    meta = {
        "schema_version": 1,
        "adjudicated": False,
        "generator": {
            "model": model,
            "prompt_file": str(prompt_file),
            "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
            "date": date.today().isoformat(),
            "n_requested": n,
            "n_valid": len(valid),
            "n_rejected": len(rejected),
        },
        "servers": keys,
        "tool_schema_digests": digests,
    }
    (out_dir / C.META_FILE).write_text(yaml.safe_dump(meta, sort_keys=False))
    (out_dir / "raw_response.txt").write_text(text)
    print(f"{out_dir}: {len(valid)} cases written, {len(rejected)} lines rejected")
    for line, reason in rejected[:10]:
        print(f"  line {line}: {reason}")
    print(
        "Next: read every case, fix or delete, set adjudicated: true in meta.yaml, then\n"
        f"  uv run dvc add {out_dir} && git commit"
    )
    return out_dir


def register(subparsers: argparse._SubParsersAction, name: str) -> None:
    p = subparsers.add_parser(name, help="draft a case set from your prompt and the registered tools")
    p.add_argument("--prompt", required=True, help="file with your generation prompt")
    p.add_argument("--out", required=True, help="output directory, e.g. data/evalsets/<name>")
    p.add_argument("--model", required=True, help="Inspect model string, e.g. anthropic/<model id>")
    p.add_argument("--servers", default="gleif,ausecon")
    p.add_argument("--n", type=int, default=20)
    p.add_argument("-M", dest="model_args", action="append", metavar="KEY=VALUE")
    p.add_argument("--force", action="store_true", help="overwrite a non-empty output directory")
    p.set_defaults(
        func=lambda a: generate(
            prompt_file=a.prompt, servers=a.servers, out=a.out, model=a.model, n=a.n,
            model_args={k: v for k, _, v in (s.partition("=") for s in a.model_args or [])}, force=a.force,
        ) and 0
    )
