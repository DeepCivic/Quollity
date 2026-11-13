# Tool environments

The MCP servers an evaluation runs against. Each has a spec in `tools/mcp/<key>.yaml`
that names the upstream, an exact pin, and how the server is launched over stdio. The
specs are committed; the fetched bytes (`tools/mcp/bin/`, `tools/mcp/vendor/`,
`tools/mcp/env/`) are not.

```sh
uv run mlops tools fetch              # download/clone each pin and verify it
uv run mlops tools discover           # launch each server and list its tools
uv run mlops tools register           # store the tool list in MLflow's MCP registry
```

`register` is the step that makes "tool registry and schema revision" in the result
contract real: the discovered tool definitions are stored under the spec's `name` and
`version` with a `mlops.schema_digest` tag (sha256 over the definitions). Registering the
same version again is a no-op if the digest matches; if the live server now advertises
different tools, the command refuses and asks for a version bump in the spec, so a schema
change is always an explicit, recorded event.

## First two servers

| Key | Upstream | Pin | Launch | Network |
| :--- | :--- | :--- | :--- | :--- |
| `gleif` | [olgasafonova/gleif-mcp-server](https://github.com/olgasafonova/gleif-mcp-server) (Go, MIT) | release `v0.9.0`, linux-amd64 `.mcpb` sha256 `608c29f1…`; tag commit `3ae59c4a…` | the binary extracted from the bundle | live, `api.gleif.org` |
| `abs` | [sambit04126/abs-mcp-server](https://github.com/sambit04126/abs-mcp-server) (Python, MIT) | commit `df830611…` | its own interpreter at `tools/mcp/env/abs` | live, `api.data.abs.gov.au` |

Both call live public APIs with no key. Answers can drift over time; the evaluation record
keeps full traces, and a record/replay layer is deferred (decision 9).

Known quirks, recorded so nobody rediscovers them:

- The GLEIF v0.9.0 binary logs `version=0.7.0` at startup; the bundle manifest says
  0.9.0. The pin is the checksum, not the self-reported string.
- The ABS checkout's `pyproject.toml` has a duplicate `authors` key that current `uv`
  rejects, and it targets the mcp 1.x API (`FastMCP`), which mcp 2.x removed. So `fetch`
  builds a separate environment: the runtime packages listed under `runtime.packages`,
  with every version constrained to the checkout's own `uv.lock`. Its Streamlit and
  Gemini extras are not installed; `GOOGLE_API_KEY` is for its chat UI, not the server.
- The ABS tools have empty descriptions in the registered schema; that is what the server
  advertises.

## Adding a server

1. Write `tools/mcp/<key>.yaml`: `name` must be `<reverse-dns>/<slug>`, `version` semver
   (MLflow's registry rules). Pin with a release asset checksum or a commit, never a branch.
2. `uv run mlops tools fetch <key>` and `discover <key>`; check the tool list is what you expect.
3. `uv run mlops tools register <key>`, then add the key to the table above with its quirks.
4. Record the choice in `docs/decisions.yaml` if it was a choice between alternatives.
