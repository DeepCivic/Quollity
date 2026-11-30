"""`quollity register verify`: call the abr and gleif tools directly and leave their answers in the
register's observations intake (dataset plan, Quollity step 6).

No model is involved. Each call goes through the same MCP launch the evaluation harness uses
(`ToolServerSpec`: a per-session `podman run -i --rm`), the answer is kept as returned, and one
Parquet file is added to `intake/observations/` that conforms to `entity_register.observations@1`.
The intake is append-only: this command never rewrites a file, and a changed answer on a later run
is a new observation (its id contains the time), not a correction.

`disagrees` is the register's side of the comparison, computed by `calls.judge`. It is None when
the answer could not be read, and the summary counts those separately: unread is not agreement.
"""

from __future__ import annotations

import argparse
import asyncio
import collections
import contextlib
import hashlib
import json
import os
import sys
import tempfile
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

import pyarrow as pa
import pyarrow.parquet as pq

from quollity.ingest import contracts
from quollity.register import calls as C

CONTRACT = "entity_register.observations@1"
LABEL_SOURCE = "tool_run"  # the plan's label for "a server was called and its answer kept"
CALL_TIMEOUT_S = 90
LOOKUPS = {"lookup_abn", "lookup_acn", "lei_lookup"}

SCHEMA = pa.schema([
    ("observation_id", pa.string()), ("entity_id", pa.string()), ("server", pa.string()),
    ("tool", pa.string()), ("arguments", pa.string()), ("result", pa.string()),
    ("observed_at", pa.timestamp("us", tz="UTC")), ("disagrees", pa.bool_()), ("label_source", pa.string()),
])


class Caller(Protocol):
    async def schemas(self, server: str) -> dict[str, dict[str, Any]]: ...
    async def call(self, server: str, tool: str, arguments: dict[str, Any]) -> dict[str, Any]: ...


class TransportError(RuntimeError):
    """The server could not be asked (start-up, timeout, protocol). Not an answer; not recorded."""


def _harness_launch(key: str) -> tuple[Any, dict[str, Any]]:
    """The evaluation harness's own launch for a server (tools/mcp/<key>.yaml), so verify and
    eval talk to the same container image, not a second copy of the server."""
    from mcp import StdioServerParameters

    from quollity.eval.tools import load_spec

    spec = load_spec(key)
    params = StdioServerParameters(command=spec.resolved_command(), args=spec.resolved_args(),
                                   env={**os.environ, **spec.resolved_env()}, cwd=spec.cwd)
    return params, spec.launch_record()


class McpCaller:
    """One stdio session per server for the whole run, opened from the harness's own specs."""

    def __init__(self, keys: list[str], launcher: Callable[[str], tuple[Any, dict[str, Any]]] | None = None):
        self.keys = keys
        self._launch = launcher or _harness_launch
        self._stack = contextlib.AsyncExitStack()
        self._sessions: dict[str, Any] = {}
        self.launches: dict[str, dict[str, Any]] = {}

    async def __aenter__(self) -> McpCaller:
        from mcp import ClientSession
        from mcp.client.stdio import stdio_client

        for key in self.keys:
            params, self.launches[key] = self._launch(key)
            try:
                read, write = await self._stack.enter_async_context(stdio_client(params))
                session = await self._stack.enter_async_context(ClientSession(read, write))
                await asyncio.wait_for(session.initialize(), CALL_TIMEOUT_S)
            except Exception as e:  # noqa: BLE001 - reported with the server's name
                await self._stack.aclose()
                raise TransportError(f"{key}: could not start the server: {e!r}") from e
            self._sessions[key] = session
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self._stack.aclose()

    async def schemas(self, server: str) -> dict[str, dict[str, Any]]:
        res = await asyncio.wait_for(self._sessions[server].list_tools(), CALL_TIMEOUT_S)
        return {t.name: t.input_schema for t in res.tools}

    async def call(self, server: str, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        try:
            res = await asyncio.wait_for(self._sessions[server].call_tool(tool, arguments), CALL_TIMEOUT_S)
        except Exception as e:  # noqa: BLE001
            raise TransportError(f"{server}.{tool}: {e!r}") from e
        text = "\n".join(c.text for c in res.content if getattr(c, "text", None) is not None)
        return {"is_error": bool(res.is_error), "text": text}


# --- the plan ---------------------------------------------------------------------------

def plan_from_sample(path: str | Path) -> list[C.Request]:
    rows = pq.read_table(path).to_pylist()
    return [r for row in rows for r in C.requests_for_sample_row(row)]


def plan_from_calls(path: str | Path) -> list[C.Request]:
    with Path(path).open() as f:
        return [C.Request.from_json(json.loads(line)) for line in f if line.strip()]


def check_against_schemas(requests: list[C.Request], schemas: dict[str, dict[str, dict[str, Any]]]) -> list[str]:
    """Problems that would make the server reject or silently ignore a call: refused before any call is made."""
    problems = []
    for call in sorted({r.call for r in requests}, key=lambda c: c.key):
        tool = schemas.get(call.server, {}).get(call.tool)
        if tool is None:
            problems.append(f"{call.server} does not advertise {call.tool}")
            continue
        props, required = tool.get("properties", {}), tool.get("required") or []
        problems += [f"{call.server}.{call.tool}: unknown argument {k!r}" for k in call.args if k not in props]
        problems += [f"{call.server}.{call.tool}: missing required {k!r}" for k in required if k not in call.args]
    return problems


# --- running it -------------------------------------------------------------------------

def observation_id(call: C.Call, entity_id: str | None, observed_at: datetime) -> str:
    raw = json.dumps([*call.key, entity_id, observed_at.isoformat()])
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


async def run_plan(caller: Caller, requests: list[C.Request], delay_s: float = 0.0,
                   clock: Callable[[], datetime] = lambda: datetime.now(UTC),
                   sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> tuple[list[dict[str, Any]], list[str]]:
    """Ask each distinct call once; one observation per request. Returns (rows, transport errors)."""
    schemas = {s: await caller.schemas(s) for s in sorted({r.call.server for r in requests})}
    problems = check_against_schemas(requests, schemas)
    if problems:
        raise ValueError("refusing to call: " + "; ".join(problems))
    answers: dict[tuple[str, str, str], tuple[str, datetime] | None] = {}
    errors: list[str] = []
    for r in requests:
        if r.call.key in answers:
            continue
        try:
            env = await caller.call(r.call.server, r.call.tool, r.call.args)
            answers[r.call.key] = (json.dumps(env, ensure_ascii=False, sort_keys=True), clock())
        except TransportError as e:
            answers[r.call.key] = None
            errors.append(str(e))
        if delay_s:
            await sleep(delay_s)
    rows, seen = [], set()
    for r in requests:
        got = answers[r.call.key]
        if got is None or (r.call.key, r.entity_id, json.dumps(r.expect, sort_keys=True)) in seen:
            continue
        seen.add((r.call.key, r.entity_id, json.dumps(r.expect, sort_keys=True)))
        result, at = got
        rows.append({"observation_id": observation_id(r.call, r.entity_id, at), "entity_id": r.entity_id,
                     "server": r.call.server, "tool": r.call.tool, "arguments": C.canonical(r.call.args),
                     "result": result, "observed_at": at, "disagrees": C.judge(r.call, result, r.expect),
                     "label_source": LABEL_SOURCE, "_origin": r.origin})
    return rows, errors


def write_intake(rows: list[dict[str, Any]], intake_dir: Path) -> Path:
    """Add one new file to the intake. Never overwrites: link(2) fails if the name exists."""
    table = pa.Table.from_pylist([{k: v for k, v in r.items() if not k.startswith("_")} for r in rows], schema=SCHEMA)
    problems = contracts.load(CONTRACT).mismatches(table.schema)
    if problems:
        raise ValueError(f"{CONTRACT}: " + "; ".join(problems))
    intake_dir.mkdir(parents=True, exist_ok=True)
    stamp = max(r["observed_at"] for r in rows).strftime("%Y%m%dT%H%M%SZ")
    digest = hashlib.sha256("".join(sorted(r["observation_id"] for r in rows)).encode()).hexdigest()[:8]
    dest = intake_dir / f"verify-{stamp}-{digest}.parquet"
    with tempfile.NamedTemporaryFile(dir=intake_dir, suffix=".tmp", delete=False) as tmp:
        pq.write_table(table, tmp.name, compression="zstd")
    try:
        os.link(tmp.name, dest)
    finally:
        os.unlink(tmp.name)
    return dest


def summarise(rows: list[dict[str, Any]]) -> list[str]:
    by: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    for r in rows:
        by[r["_origin"] or "(none)"][{True: "disagrees", False: "agrees", None: "unread"}[r["disagrees"]]] += 1
    lines = [f"{'origin':28} {'agrees':>7} {'disagrees':>10} {'unread':>7}"]
    for origin, c in sorted(by.items()):
        lines.append(f"{origin:28} {c['agrees']:>7} {c['disagrees']:>10} {c['unread']:>7}")
    # Only the lookup says whether a registry holds the number; the validator just checks digits.
    asked = [r for r in rows if r["_origin"] in C.UNISSUED_KINDS and r["tool"] in LOOKUPS]
    if asked:
        ok = sum(r["disagrees"] is False for r in asked)
        lines.append(f"never-issued rows: {ok} of {len(asked)} lookups agree the identifier is absent "
                     f"({sum(r['disagrees'] is True for r in asked)} disagree, {sum(r['disagrees'] is None for r in asked)} unread)")
    else:
        lines.append("never-issued rows: not applicable (the plan has none)")
    return lines


def _cmd(args: argparse.Namespace) -> int:
    requests = plan_from_sample(args.sample) if args.sample else plan_from_calls(args.calls)
    if args.limit:
        requests = requests[: args.limit]
    servers = sorted({r.call.server for r in requests})
    per = collections.Counter(f"{r.call.server}.{r.call.tool}" for r in requests)
    print(f"{len(requests)} requests, {len({r.call.key for r in requests})} distinct calls, servers {servers}")
    for k, n in sorted(per.items()):
        print(f"  {k}: {n}")
    if args.dry_run:
        print("dry run: no server was started, nothing was written")
        return 0
    if not args.intake:
        print("error: --intake is required unless --dry-run", file=sys.stderr)
        return 2

    async def go() -> tuple[list[dict[str, Any]], list[str], dict[str, Any]]:
        async with McpCaller(servers) as caller:
            rows, errors = await run_plan(caller, requests, args.delay)
            return rows, errors, caller.launches

    try:
        rows, errors, launches = asyncio.run(go())
    except (TransportError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if not rows:
        print("no observations to write", file=sys.stderr)
        return 1
    dest = write_intake(rows, Path(args.intake))
    # Beside the data, not in it: the intake contract has no column for what ran. The register's
    # build globs *.parquet only, so this file is ignored by it.
    dest.with_suffix(".run.json").write_text(json.dumps(
        {"written_at": datetime.now(UTC).isoformat(), "requests": len(requests), "observations": len(rows),
         "transport_errors": errors, "launch": launches, "source": args.sample or args.calls}, indent=2, default=str) + "\n")
    print("\n".join(summarise(rows)))
    print(f"wrote {len(rows)} observations to {dest}")
    if errors:
        print(f"{len(errors)} calls could not be made (not recorded):", *errors[:5], sep="\n  ", file=sys.stderr)
        return 1
    return 0


def register_cli(subparsers: argparse._SubParsersAction, name: str) -> None:
    p = subparsers.add_parser(name, help="entity register: call the abr and gleif tools and record the answers")
    sub = p.add_subparsers(dest="register_command", required=True)
    v = sub.add_parser("verify", help="call the servers directly; write observations to the register's intake")
    src = v.add_mutually_exclusive_group(required=True)
    src.add_argument("--sample", help="a `register sample` Parquet file: the plan is derived from its rows")
    src.add_argument("--calls", help="a calls.jsonl written by `quollity dataset derive`")
    v.add_argument("--intake", help="the register's intake/observations/ directory (a new file is added)")
    v.add_argument("--limit", type=int, default=0, help="only the first N requests (a trial run)")
    v.add_argument("--delay", type=float, default=0.25, help="seconds between calls; these are public services")
    v.add_argument("--dry-run", action="store_true", help="print the plan; start no server, write nothing")
    v.set_defaults(func=_cmd)
