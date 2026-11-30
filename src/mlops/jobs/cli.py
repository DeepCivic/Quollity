"""`mlops job submit | list | status | logs | cancel` (decision 60)."""

from __future__ import annotations

import argparse
import json
import sys

from mlops import jobs


def _print(obj) -> None:
    print(json.dumps(obj, indent=2))


def _run(args: argparse.Namespace) -> int:
    try:
        b = jobs.backend(args.backend)
        if args.job_command == "submit":
            extra = args.args[1:] if args.args[:1] == ["--"] else args.args
            job = b.submit(jobs.JobSpec(args.kind, tuple(extra)))
            _print(job.as_dict())
        elif args.job_command == "list":
            _print([j.as_dict() for j in b.list()])
        elif args.job_command == "status":
            _print(b.get(args.id).as_dict())
        elif args.job_command == "logs":
            sys.stdout.write(b.logs(args.id, tail=args.tail))
        elif args.job_command == "cancel":
            b.cancel(args.id)
            print(f"cancelling {args.id}; `mlops job status {args.id}` shows when it has stopped")
    except jobs.JobError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return 0


def register(subparsers: argparse._SubParsersAction, name: str) -> None:
    p = subparsers.add_parser(name, help="run train, eval, quantise or perf as a job, and follow it (docs/jobs.md)")
    p.add_argument("--backend", default="local", choices=sorted(jobs.BACKENDS), help="where jobs run (default: local)")
    sub = p.add_subparsers(dest="job_command", required=True)
    s = sub.add_parser("submit", help="queue `mlops <kind> <args>`; prints the job")
    s.add_argument("kind", choices=jobs.KINDS)
    s.add_argument("args", nargs=argparse.REMAINDER, help="the command's own arguments, after --")
    sub.add_parser("list", help="every job, newest first")
    st = sub.add_parser("status", help="one job: state, times, exit code")
    st.add_argument("id")
    lg = sub.add_parser("logs", help="the job's output so far")
    lg.add_argument("id")
    lg.add_argument("--tail", type=int, default=None, help="only the last N lines")
    c = sub.add_parser("cancel", help="stop a queued or running job")
    c.add_argument("id")
    p.set_defaults(func=_run)
