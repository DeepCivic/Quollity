# Jobs

Phase 3 of the platform plan (decision 51), as built in decision 60. A job is an ordinary
`mlops train`, `eval`, `quantise` or `perf` command, run by a backend instead of in your
terminal. The run reaches MLflow exactly as it does when you type the command, tagged
`mlops.job=<id>` so a job links to its runs.

```sh
mlops job submit train -- --config src/mlops/train/configs/assemble-v1-phi-4-mini.yaml
mlops job list                 # every job, newest first
mlops job status j-1a2b3c4d5e6f
mlops job logs j-1a2b3c4d5e6f --tail 50
mlops job cancel j-1a2b3c4d5e6f
```

Everything after `--` is the command's own arguments, passed as they are (never through a shell).

## States

| State | Means |
| :--- | :--- |
| `queued` | Waiting for its turn |
| `running` | The command is running |
| `succeeded` | It exited 0 |
| `failed` | It exited non-zero (the detail says with what), or it could not start, or its supervisor stopped without recording an ending, for example when the machine restarted |
| `cancelled` | Stopped by `cancel`, before or while running |

## The `local` backend

Jobs run on this machine as processes in the project's own environment, so a job sees what the
command sees when typed: the `.venv`, the MCP tool servers `eval` starts in podman, the fetched
llama.cpp build and the Hugging Face cache. **One job runs at a time**; the rest wait in order,
so two trainings do not compete for memory.

Each job has a folder under `runs/jobs/<id>/` (gitignored): `job.json` (what was asked, by whom),
`log` (its output), and `result.json` once it ends. A small supervisor process per job holds the
turn, runs the command and records how it ended. That folder is the only job state there is;
`MLOPS_JOBS_DIR` points somewhere else.

There are no CPU or memory limits: a local job uses the machine as it is. Resources belong to the
cloud backend, and the local one refuses a job that asks for them.

## The Jobs page

`mlops surface` has a Jobs page: pick the command, type its arguments, submit. It lists every job
with its state, who submitted it, when, and links to the runs it started; each row opens its log
and can be cancelled while queued or running. The page looks again every five seconds while
anything is queued or running.

On the team server the submitter is the signed-in person. Any signed-in member can submit, and a
job runs on the machine serving the surface with that machine's environment, including whatever
API keys and cloud credentials are set there.

## Not yet

- **The `cloud` backend** through SkyPilot (decision 51), which adds SkyPilot as a dependency.
- Jobs are not shared between machines: the local backend lists the jobs started on this one.
