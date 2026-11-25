# Connections

A connection is a name for somewhere data lives: a folder, an S3 bucket, a Google Cloud Storage
bucket or Azure Blob storage. Name it once in `connections.yaml` and DVC, MLflow and `mlops
ingest` can all use it (decision 52).

## The file

`connections.yaml` sits at the repository root and is committed. It never holds a secret.

```yaml
local:
  url: .dvcstore                      # a path is relative to this file

team-s3:
  url: s3://our-bucket/mlops
  options:
    endpoint_url: https://s3.example.org   # S3-compatible stores such as SeaweedFS
  env: [AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY]
```

| Field | Meaning |
| :--- | :--- |
| `url` | A path, or `s3://`, `gs://`, `az://`. A user, password or query string (an Azure SAS `?sig=`) is refused |
| `options` | Non-secret settings only. Allowed: S3 `endpoint_url`, `profile`; GCS `project`; Azure `account_name`. Anything else is refused |
| `env` | The **names** of the environment variables holding the credentials. Their values are never written here or shown on the surface |

The credentials themselves are the usual ones each library reads from the environment:

| Store | Typical variables |
| :--- | :--- |
| S3 | `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, or `AWS_PROFILE` |
| Google Cloud Storage | `GOOGLE_APPLICATION_CREDENTIALS` (path to a service-account file) |
| Azure | `AZURE_STORAGE_CONNECTION_STRING`, or `AZURE_STORAGE_ACCOUNT_KEY` |

Ingest and `mlops connect test` read S3 with what is installed by default. DVC needs its own
plugin for each store, which comes with the matching extra: `uv sync --extra s3`, `--extra gs` or
`--extra azure`. Without it `dvc push` stops with "requires 'dvc-s3' to be installed", even though
the Connections page shows the store as reachable.

## Commands

| Command | Does |
| :--- | :--- |
| `mlops connect list` | Print every connection, with each credential variable shown as set or not set |
| `mlops connect add NAME URL [--option k=v] [--env VAR] [--dvc [--default]]` | Add a connection to the file; with `--dvc`, also make it a DVC remote |
| `mlops connect test [NAME]` | Check each connection (or one) can be reached from this machine; exits 1 if any cannot |
| `mlops connect url NAME:PATH` | Print the full location of a path inside a connection |
| `mlops connect dvc NAME [--default]` | Make a connection a DVC remote of the same name |
| `mlops connect mlflow NAME[:PATH]` | Print the `mlflow server` command that stores artefacts there |

## Using a connection

**DVC.** `mlops connect dvc team-s3 --default`, then `dvc push` as usual. The remote lands in
`.dvc/config`, which is committed. A relative local path stays relative.

**MLflow.** `mlops connect mlflow team-s3:mlflow-artifacts` prints, for example:

```
MLFLOW_S3_ENDPOINT_URL=https://s3.example.org mlflow server --artifacts-destination s3://our-bucket/mlops/mlflow-artifacts
```

Run that to start a tracking server whose artefacts live in the bucket. Azure is translated to the
`wasbs://` address MLflow requires, so it needs `options.account_name`.

**Ingest.** `mlops ingest inspect team-s3:womblex/run-12` reads Parquet straight from the bucket.
What was read is recorded as before (decision 23), with one difference: a remote store has no
`.dvc` sidecar, so the identity is the producer's manifest if there is one beside the data, else
a hash of every file read. That hash is a second read of each file. A local connection is read as
a plain path, so a DVC sidecar still identifies it.

**Surface.** The Connections page lists each connection and tests one when you press Test.

## What has been checked

The commands, the DVC wiring and remote ingest are tested against fsspec's in-memory store and a
scratch DVC repository (`tests/test_connections.py`). `mlops connect dvc local` rewrites this
repository's `.dvc/config` byte for byte. None of it has been run against a real S3, GCS or Azure
account: there are no cloud credentials on this machine.
