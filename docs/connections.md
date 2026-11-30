# Connections

A connection is a name for somewhere data lives: a folder, an S3 bucket, a Google Cloud Storage
bucket or Azure Blob storage. Name it once in `connections.yaml` and DVC, MLflow and `quollity
ingest` can all use it (decision 52).

## The file

`connections.yaml` sits at the repository root and is committed. It never holds a secret.

```yaml
local:
  url: .dvcstore                      # a path is relative to this file

team-s3:
  url: s3://our-bucket/quollity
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

Ingest and `quollity connect test` read S3 with what is installed by default. DVC needs its own
plugin for each store, which comes with the matching extra: `uv sync --extra s3`, `--extra gs` or
`--extra azure`. Without it `dvc push` stops with "requires 'dvc-s3' to be installed", even though
the Connections page shows the store as reachable.

## Commands

| Command | Does |
| :--- | :--- |
| `quollity connect list` | Print every connection, with each credential variable shown as set or not set |
| `quollity connect add NAME URL [--option k=v] [--env VAR] [--dvc [--default]]` | Add a connection to the file; with `--dvc`, also make it a DVC remote |
| `quollity connect test [NAME]` | Check each connection (or one) can be reached from this machine; exits 1 if any cannot. A missing bucket is not reachable; an existing bucket with nothing under the prefix yet is |
| `quollity connect url NAME:PATH` | Print the full location of a path inside a connection |
| `quollity connect dvc NAME [--default]` | Make a connection a DVC remote of the same name |
| `quollity connect mlflow NAME[:PATH]` | Print the `mlflow server` command that stores artefacts there |

## Using a connection

**DVC.** `quollity connect dvc team-s3 --default`, then `dvc push` as usual. The remote lands in
`.dvc/config`, which is committed. A relative local path stays relative.

**MLflow.** `quollity connect mlflow team-s3:mlflow-artifacts` prints, for example:

```
MLFLOW_S3_ENDPOINT_URL=https://s3.example.org mlflow server --artifacts-destination s3://our-bucket/quollity/mlflow-artifacts
```

Run that to start a tracking server whose artefacts live in the bucket. Azure is translated to the
`wasbs://` address MLflow requires, so it needs `options.account_name`.

**Ingest.** `quollity ingest inspect team-s3:womblex/run-12` reads Parquet straight from the bucket.
What was read is recorded as before (decision 23), with one difference: a remote store has no
`.dvc` sidecar, so the identity is the producer's manifest if there is one beside the data, else
a hash of every file read. That hash is a second read of each file. A local connection is read as
a plain path, so a DVC sidecar still identifies it.

**Surface.** The Connections page lists each connection and tests one when you press Test.

## What has been checked

The commands, the DVC wiring and remote ingest are tested against fsspec's in-memory store and a
scratch DVC repository (`tests/test_connections.py`). `quollity connect dvc local` rewrites this
repository's `.dvc/config` byte for byte.

On 2026-11-25 the S3 path was run against SeaweedFS 4.55 (`chrislusf/seaweedfs:latest`, digest
`sha256:340bc0cbb1eb0da6472bd45a7225dd9a48bae6d72771c98ead52200b5abd4352`) in a local container,
with dummy credentials and no AWS profile. These worked:

- `quollity connect test`: reachable, a missing bucket, an empty prefix, and a refused port (answered
  in about 10 seconds)
- ingest of a directory, a trailing `/`, `*` and `**` globs and a single file, with Hive partition
  columns, and `_`-prefixed entries left out
- identity: the remote content hash equals the local hash of the same bytes, and a manifest beside
  the data is used instead
- MLflow: an artefact logged to the destination `quollity connect mlflow` prints, with
  `MLFLOW_S3_ENDPOINT_URL` set, lands in the bucket and lists back
- `quollity connect dvc` writes the remote with `endpointurl`

Not checked:

- `dvc push` and `dvc pull` to S3: DVC's S3 plugin needs `uv sync --extra s3`, which was not
  installed.
- An unroutable endpoint takes about 30 seconds to fail (botocore's own timeout); there is no limit
  of our own.
- Credentials limited to one prefix, which may be refused the bucket itself: the test then keeps the
  "reachable" answer rather than report the bucket missing.
- Any real AWS, Google Cloud Storage or Azure account. There are no cloud credentials on this
  machine, and gcsfs and adlfs are not installed.

The open risks and gaps from this phase, with where each lives in the code and a proposed fix,
are in the [remediation backlog](backlog.md) (R1 to R5).
