# Tool environments

The MCP servers an evaluation runs against. Each has a spec in `tools/mcp/<key>.yaml`
that names the upstream, an exact pin, and how the server is built and launched. The
specs are committed; the fetched bytes (`tools/mcp/bin/`, `tools/mcp/vendor/`) and the
built images are not.

```sh
uv run quollity tools fetch              # fetch each pin, verify it, build its image on podman
uv run quollity tools discover           # launch each server and list its tools
uv run quollity tools register           # store the tool list in MLflow's MCP registry
```

`discover --write-schemas tools/mcp/schemas` also writes each server's tool definitions to
`<key>.json`. Those files are what a training conversation shows the model (`quollity dataset split
--tools-dir`). The committed `gleif.json` was written on 2026-11-15 from the real container launch
(decision 32). `abr.json` was written on 2026-11-14 without the container (in-process from the pinned
checkout); regenerate it from the real launch before a reported experiment.

`register` is the step that makes "tool registry and schema revision" in the result
contract real: the discovered tool definitions are stored under the spec's `name` and
`version` with a `quollity.schema_digest` tag (sha256 over the definitions). Registering the
same version again is a no-op if the digest matches; if the live server now advertises
different tools, the command refuses and asks for a version bump in the spec, so a schema
change is always an explicit, recorded event.

## How servers run (decision 20)

Every server is a container on the host's podman, started as `podman run -i --rm` for
one MCP session over stdio and removed when the session ends. So each evaluation session
starts from fresh server state, and nothing listens on a port.

- **Images** are built by `fetch` from the pinned source, tagged
  `localhost/quollity-mcp-<key>:<pin>-<recipe hash>`. The recipe hash covers the base image
  digest, build arguments and our own Containerfile, so changing any of them builds a
  new image. Base images are pinned by digest (`podman build --from`).
- **Python dependencies inside an image are not pinned**, except gleif's. The upstream
  install steps resolve version ranges at build time. The image id is recorded on every run
  (`launch.image_id` in the contract), and it is that id, not the spec, which identifies
  what ran. A rebuild can produce a different id from the same spec. gleif is the exception
  (decision 32): `tools/mcp/containers/sanctions-au.Containerfile` installs every package
  `--no-deps` at an exact version and runs `pip check`, because `calls.py` reads error text that
  differs between mcp 1.x and 2.x. Versions are pinned, hashes are not.
- **Network.** The three live servers have network access. The three offline servers run
  with `--network none`.
- **From VSCodium's terminal** (a Flatpak), the sandbox's own podman cannot start, so the
  host's is reached through `flatpak-spawn --host podman`. That is detected automatically.
  `QUOLLITY_PODMAN` overrides the command, for example `QUOLLITY_PODMAN="podman --remote"`.

## Servers

| Key | Upstream | Pin | Network | Needs |
| :--- | :--- | :--- | :--- | :--- |
| `gleif` | civic-lab `mcp-servers/sanctions-au` 0.2.0, GLEIF tools only (Apache-2.0) | commit `33080e0f…`, own checkout | live, `api.gleif.org` | nothing |
| `ausecon` | [AnthonyPuggs/ausecon-mcp-server](https://github.com/AnthonyPuggs/ausecon-mcp-server) (Python, MIT) | `v1.18.0`, commit `0b2d925b…` | live, ABS, RBA and APRA | nothing |
| `sanctions` | civic-lab `mcp-servers/sanctions-au` 0.2.0, screening tools only (Apache-2.0) | commit `33080e0f…`, shares gleif's checkout | none | the screening snapshots at `tools/mcp/vendor/sanctions-data` |
| `abr` | [DeepCivic/civic-lab](https://github.com/DeepCivic/civic-lab) `mcp-servers/abr-au` (Apache-2.0) | commit `b20d7f92…` | live, `abr.business.gov.au` | the `abr_guid` podman secret |
| `writing` | civic-lab `mcp-servers/writing-au` (Apache-2.0) | commit `b20d7f92…` | none | nothing |
| `privacy` | civic-lab `mcp-servers/privacy-review-au` (Apache-2.0) | commit `b20d7f92…` | none | the fixture workspace at `/work` |
| `ism` | civic-lab `mcp-servers/ism-requirements-au` (Apache-2.0) | commit `b20d7f92…` | none | the fixture workspace at `/work` |

abr, writing, privacy and ism share one checkout at `tools/mcp/vendor/civic-lab`. gleif has its
own, `tools/mcp/vendor/civic-lab-sanctions`, at a later commit. If they shared one, fetching two
commits into it would leave the privacy and ism `/work` mounts at whichever was fetched last.
Between the two commits only `mcp-servers/sanctions-au/` and the top-level README changed.

gleif runs sanctions-au with `SANCTIONS_ENABLE_GLEIF=1` and `SANCTIONS_ENABLE_SCREENING=0`, so it
lists exactly the twelve GLEIF tools under the names the Go server used. Turning screening on would
change the sanctions task from "abstain" to "screen and report"; that was decided in decision 33, which
adds the `sanctions` server (screening only, no network) rather than turning it on under `gleif`.

### The screening snapshots

`sanctions` screens against snapshots in `tools/mcp/vendor/sanctions-data` (gitignored), mounted
read-only at `/data`. Build them once, offline, from the register's own raw files. Run from the repo root, with
`QUOLLITY_IMG` the image `quollity tools fetch sanctions` printed:

```sh
D=$PWD/tools/mcp/vendor/sanctions-data; R=/run/media/toothy/DeepCivic_1/datasets/entity_register/raw
podman run --rm --pull=never --network none --security-opt label=disable --userns=keep-id \
  --user $(id -u):$(id -g) -e SANCTIONS_DATA_DIR=/data -v $D:/data \
  -v $R/dfat/2026-11-13/consolidated_list.xlsx:/in/dfat.xlsx:ro -v <abf.json>:/in/abf.json:ro \
  $QUOLLITY_IMG refresh --dfat-file /in/dfat.xlsx --abf-file /in/abf.json
chmod -R a+rX $D     # the server writes owner-only files; the container user is a different uid
```

Two things to know. The register keeps only the ABF rows, and `refresh --abf-file` wants the
whole response, so the 2026-11-15 snapshot was built from the same 1,850 rows wrapped as
`{"d": {"data": <rows>, "success": true}}`: the stored "source file as received" is that
reconstruction, not the site's bytes. And a result carries `age_days` and a staleness warning
(7 days for DFAT, 35 for ABF), so an evaluation run weeks later will show different text in the
tool results from the same snapshot; the `dataset_version` in each result names what was used.

### The ABR GUID

The ABN Lookup web services need a GUID. It lives in the host's podman secret store and
is passed to the container as `ABR_GUID`; it never enters this repo or a run record (the
record names the variable, not the value). Create it once on the host:

```sh
printf %s '<your GUID>' | podman secret create abr_guid -
```

Without the secret, the `abr` container does not start.

### The `/work` workspace

`privacy` and `ism` review a project mounted read-only at `/work`. Both get the upstream
privacy-review-au fixture projects at the pinned commit: `/work/bad`, a deliberately bad
health-booking project, and `/work/clean`. Cases ask about those paths, so the workspace
is pinned with the server. The servers refuse any path outside `/work`.

## Known quirks

Recorded so nobody rediscovers them. Each was seen in a sample run on 2026-11-14.

- **gleif (before 2026-11-15, the Go v0.9.0 server, replaced by decision 32).** It logged
  `version=0.7.0`; its example BIC `DEUTDEFF` found nothing; `get_reporting_exceptions` asked a
  path GLEIF does not serve; `validate_lei` called a never-issued LEI invalid. The sanctions-au
  notes say the BIC and relationship-field defects are fixed. The two that mattered here
  (exceptions, never-issued LEIs) were checked live on 2026-11-15; the BIC one was not.
  The Go artefacts (its Containerfile, fetched binary, local patch checkout and the
  `3ae59c4a45cb-03038685` image) were removed on 2026-11-15 with the owner's approval.
- **gleif.** `get_relationships` for an entity with no parent of the requested type is
  still `not_found`: GLEIF itself answers 404. sanctions-au's message now says so and points
  to `get_reporting_exceptions`. Errors come back as plain text, `Error executing tool <name>:
  <code>: <message>`, and only the `not_found` code means "no such record".
- **gleif.** `get_reporting_exceptions` returns the direct-parent and ultimate-parent exceptions
  as separate entries. `calls.py` reads the ultimate one only.
- **ausecon.** Upstream's Dockerfile installs with `uv tool install`, which ignores its
  `uv.lock`.
- **ausecon.** The server prints a FastMCP banner on stderr, which is harmless.
- **ausecon.** The CPI index base has moved: the series is now "Sep 2025 = 100.0". So
  index levels are not stable expected answers.
- **abr.** In stdio mode, `build_index` would download the 1 GB bulk extract into a
  container that is then discarded. `ABR_ALLOW_INDEX_BUILD=0` turns it off; the server
  refuses the build.
- **writing.** Upstream's Dockerfile is fixed to `linux/arm64` for AWS AgentCore, so
  `tools/mcp/containers/writing-au.Containerfile` builds the same install for the host.
- **writing.** textstat 0.7.13 needs NLTK's `cmudict`, which pip does not install.
  Without it, `get_reading_level` failed on every call, so the Containerfile fetches it
  at build time.
- **writing.** Flesch-Kincaid scores depend on the textstat version: the upstream README
  shows -1.4 for a sentence this build scores -2.0.
- **ism.** Finding ids (`F-xxxxxxxx`) exist only within the session that produced them,
  and every session is a fresh container.

The ABS server (`sambit04126/abs-mcp-server`) was removed on 2026-11-14 in favour of
`ausecon` (decision 20). Its default API host no longer resolved.

## Adding a server

1. Write `tools/mcp/<key>.yaml`: `name` must be `<reverse-dns>/<slug>`, `version` semver
   (MLflow's registry rules). Pin with a release asset checksum or a commit, never a
   branch. Add a `container` block: `context`, optionally `file`, `base` as a digest, and
   `network: true` only if the server calls out.
2. `uv run quollity tools fetch <key>` and `discover <key>`; check the tool list is what you
   expect, then call a few tools by hand before writing cases.
3. `uv run quollity tools register <key>`, then add the key to the table above with its quirks.
4. Record the choice in `docs/decisions.yaml` if it was a choice between alternatives.
