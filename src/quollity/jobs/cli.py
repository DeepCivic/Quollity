"""`quollity job submit | list | status | logs | cancel` (decisions 60, 61)."""

from __future__ import annotations

import argparse
import json
import sys

from quollity import jobs


def _print(obj) -> None:
    print(json.dumps(obj, indent=2))


def _run(args: argparse.Namespace) -> int:
    try:
        if args.job_command == "submit":
            extra = args.args[1:] if args.args[:1] == ["--"] else args.args
            res = jobs.Resources(cpus=args.cpus, memory=args.memory, accelerators=args.gpus, infra=args.infra,
                                 use_spot=True if args.spot else None)
            job = jobs.backend(args.backend).submit(jobs.JobSpec(args.kind, tuple(extra), res))
            _print(job.as_dict())
        elif args.job_command == "list":
            _print([j.as_dict() for j in (jobs.backend(args.backend).list() if args.backend else jobs.all_jobs())])
        elif args.job_command == "status":
            _print(jobs.locate(args.id).get(args.id).as_dict())
        elif args.job_command == "logs":
            sys.stdout.write(jobs.locate(args.id).logs(args.id, tail=args.tail))
        elif args.job_command == "cancel":
            jobs.locate(args.id).cancel(args.id)
            print(f"cancelling {args.id}; `quollity job status {args.id}` shows when it has stopped")
    except jobs.JobError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return 0


def register(subparsers: argparse._SubParsersAction, name: str) -> None:
    p = subparsers.add_parser(name, help="run train, eval, quantise or perf as a job, and follow it (docs/jobs.md)")
    sub = p.add_subparsers(dest="job_command", required=True)
    s = sub.add_parser("submit", help="queue `quollity <kind> <args>`; prints the job")
    s.add_argument("--backend", default="local", choices=sorted(jobs.BACKENDS),
                   help="local: this machine, one job at a time; cloud: a machine SkyPilot provisions (default: local)")
    s.add_argument("--gpus", default=None, help="cloud: accelerators, e.g. A100:1, H100:8, L4")
    s.add_argument("--infra", default=None, help="cloud: where, e.g. runpod, vast, aws/us-east-1 (default: cheapest that fits)")
    s.add_argument("--spot", action="store_true", help="cloud: spot or interruptible capacity; restarted elsewhere if taken back")
    s.add_argument("--cpus", type=float, default=None, help="cloud: CPUs")
    s.add_argument("--memory", default=None, help="cloud: memory, e.g. 32g")
    s.add_argument("kind", choices=jobs.KINDS)
    s.add_argument("args", nargs=argparse.REMAINDER, help="the command's own arguments, after --")
    ls = sub.add_parser("list", help="every job, newest first")
    ls.add_argument("--backend", default=None, choices=sorted(jobs.BACKENDS), help="only this backend's jobs")
    st = sub.add_parser("status", help="one job: state, times, exit code")
    st.add_argument("id")
    lg = sub.add_parser("logs", help="the job's output so far")
    lg.add_argument("id")
    lg.add_argument("--tail", type=int, default=None, help="only the last N lines")
    c = sub.add_parser("cancel", help="stop a queued or running job")
    c.add_argument("id")
    p.set_defaults(func=_run)
