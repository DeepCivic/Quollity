# Quollity — guide for AI agents

A private combined distribution of [DVC](https://github.com/iterative/dvc) and
[MLflow](https://github.com/mlflow/mlflow), vendored as plain source under `packages/`.
Our own code is only `src/quollity/` (a thin package exposing versions and upstream commits)
plus the packaging and docs at the root. Everything else is someone else's code.

## Commands

[`Makefile`](Makefile) is the one command surface. Each target wraps a documented step and
adds nothing of its own. **There is no `make test` and no `make lint`** — don't guess one.

| Target | What it does | Network? |
| :--- | :--- | :--- |
| `make sync` | `uv sync` — editable install of quollity, dvc and mlflow | Yes |
| `make smoke` | `dvc --version`, `mlflow --version`, `quollity.versions()` | No |
| `make provenance` | Check the upstream commit SHAs agree across `PROVENANCE.md`, `NOTICE` and `src/quollity/__init__.py` | No |
| `make setup-tools` | Install pinned pre-commit, semgrep and detect-secrets into `.tools/`, one isolated env each, never `.venv/` | Yes |
| `make setup-cloud` | Install SkyPilot for cloud jobs into `.tools/`, its own env (`CLOUD_PROVIDERS=runpod,vast` by default) | Yes |
| `make hook` | Install the commit hook (bypassable with `--no-verify`) | No |
| `make check` | Run every hook over the whole tree (secret scan, deserialisation scan of `src/`) | No |
| `make verify` | Prove each semgrep rule fires on its vulnerable fixtures and stays silent on the safe ones | No |
| `make scan` | Scan `src/` for unsafe deserialisation | No |
| `make upstream-diff` | Shallow-clone each upstream and diff against `packages/` (recipe in `PROVENANCE.md`) | Yes |

`make smoke` proves the packages import and the CLIs start. It is not a test suite, and
saying "tests pass" on the strength of it is a claim you have not checked.

## Don't touch

| Path | Why | Instead |
| :--- | :--- | :--- |
| `packages/dvc/`, `packages/mlflow/` | Vendored upstream. An edit that isn't recorded makes `PROVENANCE.md` false and moves us away from upstream silently | Make the change, then add it to **Changes made to the upstream sources** in `PROVENANCE.md` in the same commit |
| `packages/*/LICENSE*`, `NOTICE`, `LICENSE` | Apache-2.0 obligations. Upstream licence files must stay with the code | Nothing |
| `uv.lock` | Generated | `uv lock` |
| `.venv/` | Local environment | `make sync` |
| `.tools/` | Check tooling; `uv pip install` of a scanner into `.venv/` breaks `import mlflow` | `make setup-tools` |

## Vendoring rules

- **The pin is a full 40-character commit SHA.** A branch or tag moves; it is not a pin.
- Resolve SHAs with `git ls-remote https://github.com/<owner>/<repo> HEAD`. Read the licence
  from the upstream tree, not from memory.
- When upstream is re-vendored, update the SHA in **all three** places in one commit:
  `PROVENANCE.md`, `NOTICE`, `src/quollity/__init__.py`. `make provenance` checks this.
- Every local modification to vendored code goes in the `PROVENANCE.md` change list.
  A modification that isn't listed is a defect.
- Pin exactly. No `latest`, `*`, `^`, `~` or bare major versions for tools we add. If a
  version can't be confirmed, say so rather than guessing one.
- Re-vendoring is its own commit: no unrelated change alongside it.

## Always

- Say "I could not verify this" instead of producing a confident guess. Report what you ran
  and what it printed; if a step was skipped, say so.
- Never weaken a check to get green — no dropped `--error`, no widened ignore, no
  `continue-on-error`. Fix the finding or leave the run red and say why.
- Report *not applicable* separately from *passed*. A check with nothing to look at has
  measured nothing.
- Keep diffs small: roughly under 500 changed lines and 10 code files, excluding docs,
  lockfiles, generated files and vendored re-imports. One concern per change.
- Write comments that explain **why**, not what. Prefer `rg` to `grep`.
- Record a decision in [`docs/decisions.yaml`](docs/decisions.yaml) in the same commit when a
  choice between real alternatives is made. Never edit an old record to match the present —
  add a new one and mark the old `superseded`.

## Ask first

- Before adding a dependency, or changing `.pre-commit-config.yaml`, the Makefile or `.github/workflows/`.
- Before touching more than about three files outside the one you were asked to change.
- Before deleting anything not named in the request.
- Before any change under `packages/` beyond what the request specifies.

## Never

- Commit secrets, keys or `.env` files.
- Run `git commit --no-verify`, or route around a gate you don't understand. Report it.
- Claim anything blocks a merge. Nothing here does; CI reports, and branch protection is a forge setting.
- Scan or "fix" `packages/` with our rules. The semgrep rules and secret scan are scoped to our own code; `packages/` is excluded on purpose.

## Security note for this stack

DVC and MLflow load serialised artefacts. `pickle`, `joblib.load`, `torch.load` without
`weights_only=True` and `yaml.load` without a safe loader execute whatever the file author
put in it. When writing or reviewing code under `src/` that loads a model, checkpoint or
pipeline file, say so to the user in a sentence. `make scan` flags these in `src/`; a finding is suppressed per line with a stated reason, never blanket. Don't "fix" this inside `packages/` — see
Don't touch.

## Two layers

`AGENTS.md` is the canonical guide. [`CLAUDE.md`](CLAUDE.md) is a one-line import because
Claude Code reads that filename and not this one. Keep content here; Claude-specific
additions go below the import in `CLAUDE.md`.
