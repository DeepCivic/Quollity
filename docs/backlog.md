# Remediation backlog

Known risks and gaps that are recorded but not fixed yet. One entry per item; ids (`R1`, `R2`, ...)
are stable and never reused. When an item is fixed, set its status to `done` and name the commit;
don't delete the entry. Why this is a file and not GitHub issues: decision 53.

Status is `open`, `done` or `wontfix` (with a reason).

## R1 `dvc push` / `dvc pull` to an S3 connection is untested

- **From:** phase 1, Connections (decision 52)
- **Gap:** Nothing has pushed to or pulled from an S3 connection through DVC. DVC's S3 plugin
  (dvc-s3) comes only with `uv sync --extra s3` (`s3 = ["dvc[s3]"]` in `pyproject.toml`), which the
  owner put off. Until then a connection can test as reachable on the Connections page while
  `dvc push` stops with "requires 'dvc-s3' to be installed".
- **Where:** `write_dvc_remote()` and `dvc_url()`, [src/mlops/connections.py:235-262](../src/mlops/connections.py#L235-L262);
  CLI `mlops connect dvc NAME` ([connections.py:310-312](../src/mlops/connections.py#L310-L312)).
- **Reproduce:** `uv sync --extra s3`, start SeaweedFS as in [connections.md](connections.md#what-has-been-checked),
  `mlops connect dvc team-s3 --default`, then `dvc push` and `dvc pull` with `AWS_PROFILE` unset.
- **Proposed fix:** with the owner's go-ahead for the extra, run that round trip against SeaweedFS and
  record the result in connections.md. No code change expected.
- **Status:** open

## R2 A sub-path can escape a local connection's root folder

- **From:** phase 1, Connections (decision 52)
- **Risk:** `Connection.location()` joins the sub-path onto the root with `base / sub`. An absolute
  sub-path replaces the root, and `..` is not resolved, so `local:/etc/passwd` names `/etc/passwd`
  and `local:../../x` names a folder outside the store. Ingest reads whatever that names.
- **Where:** `Connection.location()`, [src/mlops/connections.py:69-75](../src/mlops/connections.py#L69-L75);
  reached through `split_spec()` ([connections.py:160-172](../src/mlops/connections.py#L160-L172)),
  CLI `mlops connect url` ([connections.py:305-309](../src/mlops/connections.py#L305-L309)) and
  `mlops ingest` ([src/mlops/ingest/reader.py:116-124](../src/mlops/ingest/reader.py#L116-L124)).
- **Reproduce:** a `connections.yaml` with `local: {url: store}`, then
  `mlops connect --file connections.yaml url local:/etc/passwd` prints `/etc/passwd` (run 2026-11-25).
- **Proposed fix:** in `location()`, resolve `base / sub.lstrip("/")` and refuse it with
  `ConnectionsError` unless it is `base` or inside it (`Path.is_relative_to`). For remote kinds,
  refuse `..` segments in the sub-path. Add tests for both.
- **Status:** open

## R3 Test has no timeout of its own

- **From:** phase 1, Connections (decision 52)
- **Risk:** an unroutable S3 endpoint takes about 30 seconds to fail, on botocore's default connect
  timeout. The surface's Test button calls it synchronously, so the request (and a worker) is held
  for that long.
- **Where:** `test()`, [src/mlops/connections.py:211-230](../src/mlops/connections.py#L211-L230);
  CLI `mlops connect test` ([connections.py:300-304](../src/mlops/connections.py#L300-L304));
  surface `GET /api/connections/{name}/test`, [src/mlops/surface/api.py:136-144](../src/mlops/surface/api.py#L136-L144).
- **Reproduce:** an S3 connection with `endpoint_url: http://10.255.255.1` (unroutable), then
  `mlops connect test NAME` and time it.
- **Proposed fix:** run the check in a worker thread and give up after a fixed limit (for example 10
  s) with `"reachable": false, "detail": "no answer within 10 s"`; for S3 also pass botocore
  `connect_timeout`/`retries` through `config_kwargs`. Test it with a fake filesystem that sleeps.
- **Status:** open

## R4 `--env` accepts an access key ID; Test detail can show the AWS profile name

- **From:** phase 1, Connections (decision 52)
- **Risk:** two leaks of identifying values. (a) `env` is validated only as an upper-case name, so an
  AWS access key ID (`AKIA` then 16 upper-case letters or digits) is accepted as a variable name, written to the
  committed `connections.yaml` and shown on the surface. (b) A failing Test reports the first line of
  the exception, and botocore's `ProfileNotFound` quotes the profile name. This host's
  `AWS_PROFILE` (an SSO profile) has the account ID in its name, so it would appear in CLI output and
  on the Connections page.
- **Where:** (a) `_ENV_NAME`, [src/mlops/connections.py:50](../src/mlops/connections.py#L50), checked at
  [connections.py:123-125](../src/mlops/connections.py#L123-L125); CLI `--env`,
  [connections.py:333](../src/mlops/connections.py#L333). (b) the catch-all in `test()`,
  [connections.py:229-230](../src/mlops/connections.py#L229-L230).
- **Reproduce:** (a) a connection whose `env` lists a 20-character `AKIA...` key ID loads, and `mlops connect list`
  shows it. (b) with a made-up profile,
  `AWS_PROFILE=111122223333_FakeRole AWS_CONFIG_FILE=/dev/null mlops connect test k` printed
  `ProfileNotFound: The config profile (111122223333_FakeRole) could not be found` (run 2026-11-25).
- **Proposed fix:** (a) refuse env names that look like credentials (`^(AKIA|ASIA)[A-Z0-9]{16}$`,
  and any 12-digit run). (b) in `test()`, replace the values of `AWS_PROFILE` and of the
  connection's `profile` option in the detail with `<profile>`, and mask any 12-digit run. Tests for
  both, using made-up values.
- **Status:** open

## R5 `platform-connections` is not pushed and has no PR

- **From:** phase 1, Connections (decision 52)
- **Gap:** commits c984b05 and 97d76b9 (and this backlog) are on the local branch
  `platform-connections` only.
- **Where:** git, not code.
- **Proposed fix:** the owner says yes, then `git push -u origin platform-connections` and a PR to
  `main`. Pushing is outward-facing, so it waits for the owner.
- **Status:** open
