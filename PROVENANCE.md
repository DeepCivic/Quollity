# Provenance

This repository contains copies of the source code of three upstream projects. They were copied on 2026-11-12
as plain files. No git history, tags, submodules or remotes came with them, and this tree has no
connection to the upstream repositories.

## Sources

| Path | Upstream | Commit | Commit date | License |
|---|---|---|---|---|
| `packages/dvc/` | https://github.com/iterative/dvc | `b59add99ee667f2b352cc1be337619f965fe3fea` | 2026-11-06 | Apache-2.0 (`packages/dvc/LICENSE`) |
| `packages/mlflow/` | https://github.com/mlflow/mlflow | `645e9d8844afa7fd5bdc198a1def7f407c624d3b` | 2026-11-12 | Apache-2.0 (`packages/mlflow/LICENSE.txt`) |
| `packages/mlflow/mlflow/assistant/skills/` | https://github.com/mlflow/skills (an MLflow git submodule, copied in directly) | `630316930230d971e3c555c0be0279506a91c069` | 2026-11-12 | Apache-2.0 (`packages/mlflow/mlflow/assistant/skills/LICENSE`) |

The closest released upstream versions are DVC 3.67.1 and MLflow 3.18.1.dev0 (MLflow's development
version string). The DVC commit is newer than the 3.67.1 tag.

## Changes made to the upstream sources

All changes were made to remove dependencies on git metadata. The source code of either
library is otherwise unchanged.

**DVC (`packages/dvc/`)**
- `pyproject.toml`: removed `setuptools_scm` from the build requirements and deleted the
  `[tool.setuptools_scm]` table. Replaced `dynamic = ["version"]` with the static
  `version = "3.67.2.dev0+quollity"`.
- `dvc/_version.py`: added as a static file. setuptools_scm used to generate it at build time.
- `.gitignore`: removed the `/dvc/_version.py` entry so the static file gets tracked.
- Deleted: `.github/`, `.gitattributes`, `.git-blame-ignore-revs`, `.mailmap`,
  `.pre-commit-config.yaml`.

**MLflow (`packages/mlflow/`)**
- `mlflow/assistant/skills/`: the git submodule's contents were copied in at the commit listed
  above, replacing the empty submodule directory.
- Deleted: `.github/`, `.gitmodules`, `.gitattributes`, `.git-blame-ignore-revs`,
  `.pre-commit-config.yaml`.

**Left as-is**
- The upstream `.gitignore` files have no effect until this tree is put in a repository.
  They're kept for when it is.
- `packages/dvc/.dvc/` is DVC's own project config. It's empty and has no remote.
- At runtime, both libraries still work with git: DVC tracks data alongside a git repo,
  and MLflow records the git commit of a run. That is how the libraries behave, not a
  link to upstream.

## Added by this package

`pyproject.toml`, `src/quollity/`, `README.md`, `NOTICE`, `LICENSE` (copy of Apache-2.0),
`.gitignore`, `AGENTS.md`, `CLAUDE.md`, `Makefile`, `docs/decisions.yaml`,
`.github/pull_request_template.md`, `.github/workflows/ci.yml`, `.pre-commit-config.yaml`,
`controls/.secrets.baseline`, and this file.

Derived from another project (not vendored upstream code):

| Path | Derived from | Commit | License | Changes |
|---|---|---|---|---|
| `controls/rules/deserialisation.yaml`, `controls/tests/deserialisation.py` | https://github.com/DeepCivic/runwAI (`controls/rules/`, `controls/tests/`) | `d73d92294492607443892cd41351b97ef5832581` | Apache-2.0 | Python rules only; rule ids renamed `runwai-*` to `quollity-*`; control/ISM metadata removed |

The agent guidance, Makefile layout, PR template and decision-log shape follow practices in
the same repository (structure and ideas, text rewritten for this project).

## Pulling in upstream changes

```sh
git clone --depth 1 https://github.com/iterative/dvc /tmp/dvc-up
diff -ru --exclude=.git packages/dvc /tmp/dvc-up
```

Review the diff, copy the changes over, then redo the changes listed above. Do the same for
mlflow and mlflow/skills. Afterwards, update the commit hashes in this file and in
`src/quollity/__init__.py`, and add any new changes to the list above.
