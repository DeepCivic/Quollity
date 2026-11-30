# Evidence bundles

`quollity bundle export` copies an evaluation run's evidence out of MLflow into plain files
with a checksum each. `quollity bundle verify` checks such a directory and needs nothing but
the directory. The MLflow run stays the record (decision 5); a bundle is a copy that does
not depend on MLflow's storage format (decision 42).

```sh
uv run quollity bundle export <eval run id> --out bundles/<name>
uv run quollity bundle verify bundles/<name>          # exit 1 on any problem
```

## What is in one

| File | Holds | Comes from |
| :--- | :--- | :--- |
| `manifest.json` | Run id, status and times; which result versions are present; pack and adapter; the run's `quollity.*` and `inspect.*` tags; our versions and upstream commits | The run |
| `result-v1.json`, `result-v2.json` | The result contracts as recorded. A run from before version 2 has only the first | The run's `evaluation/` artefacts |
| `samples.jsonl` | One sample per line, from the newest contract version present | That contract |
| `lineage.json` | The dataset identity, and the model under test followed by each parent back to its base | The LoggedModels' `quollity.lineage.*` tags |
| `artifacts/` | Every artefact of the run, as stored | The run |
| `checksums.json` | sha256 of every other file | The files |

Nothing in a bundle is computed from the clock, so exporting the same run twice gives the
same files.

## What `verify` reports

| Line | Means |
| :--- | :--- |
| `ok: <dir>` | Every listed file is present and unchanged, and no file was added |
| `missing: <path>` | Listed in `checksums.json`, not on disk |
| `changed: <path>` | On disk, with different content |
| `added: <path>` | On disk, not listed |
| `unsafe path in checksums.json: <path>` | The checksum file names a path outside the bundle. Nothing else is checked |
| `missing: checksums.json` | Not a bundle, or its checksum file is gone |
| `unreadable: checksums.json` | The checksum file is not JSON, or not a map of path to sha256. Nothing else is checked |
| `symlink: <path>` | A symbolic link inside the bundle. An export never writes one, and `verify` does not read through it |

A checksum shows a file is the one that was exported. It does not show who exported it or
that the run was honest: the checksum file is not signed, and anyone who can edit a file
can also edit its checksum.

## What it does not do

- **Traces are not exported.** `manifest.json` says so under `not_exported`. The Inspect
  log, where the run has one as an artefact, is under `artifacts/`.
- **A bundle cannot be imported back into MLflow.**
- **Only evaluation runs.** A run with no result contract is refused.
- **The dataset and the model weights are not copied.** `lineage.json` holds their
  identities (hash, ids, revisions).
