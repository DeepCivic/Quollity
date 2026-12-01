# Jobs

Phase 3 of the platform plan (decision 51), as built in decision 60. A job is an ordinary
`quollity train`, `eval`, `quantise` or `perf` command, run by a backend instead of in your
terminal. The run reaches MLflow exactly as it does when you type the command, tagged
`quollity.job=<id>` so a job links to its runs.

```sh
quollity job submit train -- --config src/quollity/train/configs/assemble-v1-phi-4-mini.yaml
quollity job list                 # every job, newest first
quollity job status j-1a2b3c4d5e6f
quollity job logs j-1a2b3c4d5e6f --tail 50
quollity job cancel j-1a2b3c4d5e6f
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
`QUOLLITY_JOBS_DIR` points somewhere else.

There are no CPU or memory limits: a local job uses the machine as it is. Resources belong to the
cloud backend, and the local one refuses a job that asks for them.

## The Jobs page

`quollity surface` has a Jobs page: pick the command, type its arguments, submit. It lists every job
with its state, who submitted it, when, and links to the runs it started; each row opens its log
and can be cancelled while queued or running. The page looks again every five seconds while
anything is queued or running.

On the team server the submitter is the signed-in person. Any signed-in member can submit, and a
job runs on the machine serving the surface with that machine's environment, including whatever
API keys and cloud credentials are set there.

## The `cloud` backend

A job on a machine SkyPilot provisions on your provider (RunPod, Vast.ai, AWS, GCP, Kubernetes and
others), removed when the job ends (decision 61). It is a SkyPilot managed job, so if a spot machine
is taken back it is restarted on another, and the state shows `running` with "restarting on another".

```sh
quollity job submit --backend cloud --gpus A100:1 --infra runpod --spot train -- --config <config> --device cuda
```

`--gpus` gets a machine with a GPU and the CUDA build of torch; `--device cuda` is what makes training use it.
Without it the run takes `device` from the config, which defaults to `cpu`. The override is tagged
`quollity.train.device_override`, so the record says it was not the config's value.

`--gpus` takes SkyPilot's form (`A100:1`, `H100:8`, `L4`); `--infra` names the provider, optionally
with a region (`aws/us-east-1`); leave it out for the cheapest that fits. `--cpus` and `--memory`
(`32g`) also apply here.

### Once per machine

1. `make setup-cloud` installs SkyPilot 0.14.2 in its own environment under `.tools/` (it cannot
   share `.venv`: it needs an older `click` than transformers allows). The default providers are
   RunPod and Vast.ai; `make setup-cloud CLOUD_PROVIDERS=runpod,aws` chooses others. Azure is not
   offered: SkyPilot's Azure support needs a pre-release package.
2. Give SkyPilot the provider's credentials and check them: `.tools/bin/sky check`. Set
   `jobs: {controller: {consolidation_mode: true}}` in `~/.sky/config.yaml` (a setting in SkyPilot
   0.14.2's config schema) so the job controller runs in SkyPilot's API server on this machine rather
   than on a small cloud machine of its own. SkyPilot also
   starts a local API server in the background the first time it is used.

### What a cloud job needs, and is refused without

| Needs | Why |
| :--- | :--- |
| `MLFLOW_TRACKING_URI` set to an `http(s)` MLflow server the cloud machine can reach | That is where its runs go; it cannot reach a SQLite file on this machine |
| DVC's default remote is a cloud store (`quollity connect dvc <name> --default`, then `dvc push`) | The job runs `dvc pull` there; it cannot reach `.dvcstore` on this machine |
| The connection's credential variables set here | They are passed to the job as SkyPilot secrets |

The machine syncs this checkout (without what `.gitignore` leaves out), installs uv 0.13.8, runs
`uv sync --frozen` with the `train` and `eval` extras (and the store's extra, such as `s3`), pulls the
data, and runs the command. With `--gpus`, torch is swapped for the CUDA 13.2 build of the same
version after `uv sync`, because `uv.lock` takes torch from the CPU index (decision 8).

Credentials go as SkyPilot secrets, never in the task's text or in `runs/jobs/cloud/<id>/job.json`
(which keeps their names only): the connection's variables, and any of `MLFLOW_TRACKING_TOKEN`,
`MLFLOW_TRACKING_USERNAME`, `MLFLOW_TRACKING_PASSWORD`, `QUOLLITY_JOB_CLIENT_ID`,
`QUOLLITY_JOB_CLIENT_SECRET`, `QUOLLITY_OIDC_ISSUER` and `HF_TOKEN` that are set here.

### Signing a cloud job in to the team server

A person's sign-in token lasts five minutes and a training job runs for hours, so a job signs in as
a service account with the OAuth client credentials grant, fetching a fresh token before the last
expires (`quollity.jobs.signin`). Once, in Keycloak's admin console, realm `quollity`:

1. Create a client `quollity-jobs`: client authentication on, service accounts on, standard flow off.
   Copy its secret.
2. On that client, add two mappers: an **Audience** mapper with included client audience `quollity`
   (the team server checks it), and a **Group Membership** mapper with token claim name `groups`,
   full group path off.
3. Under the client's service account roles, open the service account user and add it to each
   team's group (`team-<name>`) whose projects jobs should write to.

Then set `QUOLLITY_JOB_CLIENT_ID=quollity-jobs`, `QUOLLITY_JOB_CLIENT_SECRET` and `QUOLLITY_OIDC_ISSUER` where you
submit. MLflow records the service account (`service-account-quollity-jobs`) as each run's user; the
person who submitted the job is in the run's `quollity.submitted_by` tag, and every run a job starts
also carries `quollity.job`.

### Known limits

- **Never launched from here.** Written on a machine with no cloud account: SkyPilot itself built
  and read every task shape in the tests, and its queue, logs and cancel calls ran against a local
  SkyPilot with no jobs, but no machine has been provisioned. The first real job is the test.
- `eval` jobs start their MCP tool servers in podman, which a cloud machine does not have by
  default, so eval is for the local backend for now.
- The CUDA build assumes a driver recent enough for CUDA 13.2. On an older one, torch falls back
  to the CPU and the job runs slowly rather than failing.

## Not yet

- Jobs are not shared between machines: each lists the jobs submitted from it.
