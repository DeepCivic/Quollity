"""Talk to SkyPilot for the cloud job backend (decision 61). Run by SkyPilot's own interpreter.

SkyPilot pins click below 8.2 while transformers needs 8.4.2 or later, so it cannot share the
project's environment. `make setup-cloud` installs it as a tool in its own (.tools/envs/skypilot),
and quollity.jobs.cloud runs this file with that interpreter: one JSON request on stdin, one JSON
answer on stdout. It imports nothing from quollity for the same reason.

Every call goes through SkyPilot's SDK, not its CLI's printed tables, so the answers are data.
"""

from __future__ import annotations

import io
import json
import os
import sys

_FIELDS = ["job_id", "job_name", "status", "submitted_at", "start_at", "end_at", "failure_reason", "infra",
           "resources", "recovery_count"]


def _record(r) -> dict:
    status = getattr(r, "status", None)
    out = {f: getattr(r, f, None) for f in _FIELDS}
    out.update(sky_id=out.pop("job_id"), name=out.pop("job_name"), status=getattr(status, "value", status))
    return out


def main(req: dict) -> dict:
    import sky

    op = req["op"]
    if op in ("launch", "validate"):
        t = req["task"]
        task = sky.Task(name=t["name"], setup=t["setup"], run=t["run"], envs=t["envs"], secrets=t["secrets"],
                        workdir=t["workdir"])
        task.set_resources(sky.Resources(**t["resources"]))
        if op == "validate":  # SkyPilot's own reading of the task, with nothing launched
            config = task.to_yaml_config()
            config.pop("secrets", None)
            return {"task": config}
        job_ids, _handle = sky.get(sky.jobs.launch(task, name=t["name"]))
        return {"sky_id": (job_ids or [None])[0]}
    if op == "queue":
        from sky import exceptions

        try:
            records = sky.get(sky.jobs.queue_v2(refresh=req.get("refresh", False), fields=_FIELDS, name_match="j-"))[0]
        except exceptions.ClusterNotUpError:
            return {"jobs": []}  # no jobs controller yet: SkyPilot's way of saying there are no jobs
        return {"jobs": [_record(r) for r in records if (r.job_name or "").startswith("j-")]}
    if op == "cancel":
        sky.get(sky.jobs.cancel(name=req["name"]))
        return {"ok": True}
    if op == "logs":
        out = io.StringIO()
        sky.jobs.tail_logs(name=req["name"], follow=False, tail=req.get("tail"), output_stream=out)
        return {"log": out.getvalue()}
    raise ValueError(f"unknown op {op!r}")


if __name__ == "__main__":
    # SkyPilot prints progress to stdout, sometimes from child processes. Keep the real stdout for the
    # answer alone and point file descriptor 1 at stderr, so nothing else can land in the JSON.
    answer_fd = os.dup(1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    try:
        answer = main(json.load(sys.stdin))
    except Exception as e:  # noqa: BLE001 - every failure goes back as an answer the caller can show
        answer = {"error": f"{type(e).__name__}: {e}"}
    with os.fdopen(answer_fd, "w") as out:
        json.dump(answer, out, default=str)
