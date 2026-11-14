# Tool environments

The MCP servers an evaluation runs against. Each has a spec in `tools/mcp/<key>.yaml`
that names the upstream, an exact pin, and how the server is built and launched. The
specs are committed; the fetched bytes (`tools/mcp/bin/`, `tools/mcp/vendor/`) and the
built images are not.

```sh
uv run mlops tools fetch              # fetch each pin, verify it, build its image on podman
uv run mlops tools discover           # launch each server and list its tools
uv run mlops tools register           # store the tool list in MLflow's MCP registry
```

`discover --write-schemas tools/mcp/schemas` also writes each server's tool definitions to
`<key>.json`. Those files are what a training conversation shows the model (`mlops dataset split
--tools-dir`). The committed `abr.json` and `gleif.json` were written on 2026-11-14 without the container
(gleif over stdio from the pinned binary, abr in-process from the pinned checkout); regenerate them from the
real launch before a reported experiment.

`register` is the step that makes "tool registry and schema revision" in the result
contract real: the discovered tool definitions are stored under the spec's `name` and
`version` with a `mlops.schema_digest` tag (sha256 over the definitions). Registering the
same version again is a no-op if the digest matches; if the live server now advertises
different tools, the command refuses and asks for a version bump in the spec, so a schema
change is always an explicit, recorded event.

## How servers run (decision 20)

Every server is a container on the host's podman, started as `podman run -i --rm` for
one MCP session over stdio and removed when the session ends. So each evaluation session
starts from fresh server state, and nothing listens on a port.

- **Images** are built by `fetch` from the pinned source, tagged
  `localhost/mlops-mcp-<key>:<pin>-<recipe hash>`. The recipe hash covers the base image
  digest, build arguments and our own Containerfile, so changing any of them builds a
  new image. Base images are pinned by digest (`podman build --from`).
- **Python dependencies inside an image are not pinned.** The upstream install steps
  resolve version ranges at build time. The image id is recorded on every run
  (`launch.image_id` in the contract), and it is that id, not the spec, which identifies
  what ran. A rebuild can produce a different id from the same spec.
- **Network.** The three live servers have network access. The three offline servers run
  with `--network none`.
- **From VSCodium's terminal** (a Flatpak), the sandbox's own podman cannot start, so the
  host's is reached through `flatpak-spawn --host podman`. That is detected automatically.
  `MLOPS_PODMAN` overrides the command, for example `MLOPS_PODMAN="podman --remote"`.

## Servers

| Key | Upstream | Pin | Network | Needs |
| :--- | :--- | :--- | :--- | :--- |
| `gleif` | [olgasafonova/gleif-mcp-server](https://github.com/olgasafonova/gleif-mcp-server) (Go, MIT) | release `v0.9.0`, linux-amd64 `.mcpb` sha256 `608c29f1…` | live, `api.gleif.org` | nothing |
| `ausecon` | [AnthonyPuggs/ausecon-mcp-server](https://github.com/AnthonyPuggs/ausecon-mcp-server) (Python, MIT) | `v1.18.0`, commit `0b2d925b…` | live, ABS, RBA and APRA | nothing |
| `abr` | [DeepCivic/civic-lab](https://github.com/DeepCivic/civic-lab) `mcp-servers/abr-au` (Apache-2.0) | commit `b20d7f92…` | live, `abr.business.gov.au` | the `abr_guid` podman secret |
| `writing` | civic-lab `mcp-servers/writing-au` (Apache-2.0) | commit `b20d7f92…` | none | nothing |
| `privacy` | civic-lab `mcp-servers/privacy-review-au` (Apache-2.0) | commit `b20d7f92…` | none | the fixture workspace at `/work` |
| `ism` | civic-lab `mcp-servers/ism-requirements-au` (Apache-2.0) | commit `b20d7f92…` | none | the fixture workspace at `/work` |

The four civic-lab servers share one checkout at `tools/mcp/vendor/civic-lab`.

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

- **gleif.** The v0.9.0 binary logs `version=0.7.0` at startup, while the bundle manifest
  says 0.9.0. The pin is the checksum, not the self-reported string.
- **gleif.** The tool's own example BIC, `DEUTDEFF`, finds nothing, while `DEUTDEFFXXX`
  finds Deutsche Bank.
- **gleif.** `get_relationships` for an entity with no parent of the requested type
  returns "LEI record not found in GLEIF database", although the LEI exists.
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
2. `uv run mlops tools fetch <key>` and `discover <key>`; check the tool list is what you
   expect, then call a few tools by hand before writing cases.
3. `uv run mlops tools register <key>`, then add the key to the table above with its quirks.
4. Record the choice in `docs/decisions.yaml` if it was a choice between alternatives.
