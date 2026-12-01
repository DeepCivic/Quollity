# Notebooks

JupyterLab in the project's own environment, the way Kaggle and SageMaker Studio do it (decision 66):
every notebook starts from one image holding the environment, datasets are mounted read-only, and your
work is kept in a folder that outlives the session. Two ways in:

- **On your own machine:** `quollity notebook`. No sign-in, loopback only.
- **For a team:** a JupyterHub beside the team services. Each member signs in and gets their own
  container of the same image.

## What a notebook sees

| Where | What | Kaggle / SageMaker equivalent |
| :--- | :--- | :--- |
| `<repo>/notebooks/` | Where JupyterLab opens. Your notebooks live here | `/kaggle/working`, the space's own disk |
| `/quollity/input/` | The project's `data/` folder, read-only. Pull with `dvc pull` on the host first | `/kaggle/input` |
| `<repo>/` | The repository, at the same path as on the host, so `import quollity` is this checkout's code and a run records its commit | — |
| `~/.cache/huggingface` | The host's model cache, so a model is downloaded once | — |

The image holds the `train`, `eval` and `notebook` dependencies, with the CPU build of torch. Your
code is not baked in: `src/` is read from the mounted repository, so editing it needs no rebuild. A change
to `pyproject.toml`, `uv.lock` or `packages/` gives the image a new tag, and the next start builds it.

## On your own machine

```sh
uv run quollity notebook            # builds the image the first time (several minutes, about 5 GB)
uv run quollity notebook --port 8890
uv run quollity notebook build      # build only; prints the image's tag on the last line
```

Open the `http://127.0.0.1:8888/lab?token=…` link it prints. Ctrl+C stops it; the container is removed and
your notebooks stay in `notebooks/`. Here the repository is read-write, as it is in your own terminal.

Runs go to the project's own record (`mlflow.db` at the repository root), the same one `quollity train`
uses, unless `MLFLOW_TRACKING_URI` is set when you start it.

## For a team

The team services must be up first (docs/team.md). On the server, from the repository root:

```sh
export QUOLLITY_NOTEBOOK_IMAGE=$(uv run quollity notebook build | tail -1)
podman compose -f deploy/notebooks/compose.yaml up -d --build
```

Then open http://localhost:4182 and sign in. Set these as for the team services, in a file outside the
repository (docs/team.md, "Secrets"):

| Variable | What |
| :--- | :--- |
| `QUOLLITY_REPO` | The repository's absolute path on the server |
| `QUOLLITY_NOTEBOOK_IMAGE` | The tag `quollity notebook build` prints |
| `QUOLLITY_HF_CACHE` | The server's model cache folder, e.g. `/home/<you>/.cache/huggingface` |
| `QUOLLITY_OIDC_CLIENT_SECRET` | The same client secret the team services use |
| `QUOLLITY_OIDC_ISSUER`, `QUOLLITY_OIDC_CLIENT_ID` | Only for another sign-in provider (docs/team.md) |
| `QUOLLITY_NOTEBOOKS_URL` | Only behind TLS: `https://<domain>:7443` |

A member's container differs from the one-person layout in two ways. The repository is **read-only**, and
`notebooks/` is split. `notebooks/shared/` is the team's folder in the repository. `notebooks/<member>/` is
that person's own podman volume (`quollity-notebook-<member>`), kept when their server stops. The hub creates
both folders before a member's first start (podman cannot create them inside a read-only mount), and refuses
a user name that is not plain lowercase letters, digits, `.`, `-` and `_`, since it becomes a folder name.
Anyone the sign-in provider signs in can use the hub, as with the surface.

**Serving other machines:** start the team services with `compose.tls.yaml` (docs/team.md). Caddy then
serves the hub at `https://<domain>:7443`. Start the hub with `QUOLLITY_NOTEBOOKS_URL` and
`QUOLLITY_OIDC_ISSUER=https://<domain>:9443/realms/quollity` set.

**A realm imported before this change** does not know the hub's sign-in callback, because Keycloak reads
the realm file on first start only. Add `http://localhost:4182/hub/oauth_callback` (or the https one) to the
`quollity` client's redirect URIs in Keycloak's admin console. Another provider needs the same URL added on
its side.

## On the surface

The surface's Notebooks page (docs/surface.md) links to the hub and to each notebook in `notebooks/`. Start
the surface with `--notebooks-url http://localhost:4182` (or the https address behind TLS), or set
`QUOLLITY_NOTEBOOKS_URL` in its shell. Without it the page shows the `quollity notebook` command instead.

## Known limits

- **A team notebook cannot log runs to MLflow yet (R18).** The repository is read-only there, so runs go
  to the team server, which needs the member's sign-in on every request. A person's ID token lasts five
  minutes and is not passed into the container yet. `quollity notebook` on your own machine is unaffected.
- **No GPU in a notebook (R19).** The image has the CPU build of torch and no device is passed in. GPU
  work goes through a cloud job (docs/jobs.md) or a rented box (docs/remote-gpu.md).
- **Idle servers are not stopped.** A member's server runs until they stop it (File, Hub Control Panel)
  or the hub restarts.
- **The hub can do anything the server's user can.** It holds podman's API socket to start members'
  containers, and whoever reaches that socket can run anything as that user.

## Licences

JupyterHub, JupyterLab, OAuthenticator and DockerSpawner are BSD-3-Clause; redistribution needs the
copyright notice and licence kept. JupyterLab 4.6.6 also bundles 275 JavaScript packages, listed in
`share/jupyter/lab/static/third-party-licenses.json` in its wheel. They were read on 2026-12-01. Most are
MIT (121), BSD-3-Clause (123), ISC (17), Apache-2.0 (6) or BSD-2-Clause (4). Four need a note:

| Package | Licence | What it means for redistribution |
| :--- | :--- | :--- |
| `@fortawesome/fontawesome-free` 5.15.4 | CC-BY-4.0 (icons), OFL-1.1 (fonts), MIT (code) | Keep the attribution in its licence file |
| `dompurify` 3.4.16 | MPL-2.0 or Apache-2.0 | Taken under Apache-2.0 |
| `elkjs` 0.9.3 | EPL-2.0 | Weak copyleft: unmodified redistribution is allowed with the licence. A change to elkjs itself would have to be published |
| `khroma` 2.1.0 | Not tagged in the manifest; its text is MIT | MIT |

Nothing here modifies any of them. The `jupyterlab_pygments` extension bundles two packages, both MIT.

## What has been checked

On the owner's machine (rootless podman 6.2, SELinux enforcing), 2026-12-01:

- **The image** builds from the Containerfile, including the Debian snapshot apt source: 12.5 minutes,
  5.1 GB. `QUOLLITY_RUN_SLOW=1 uv run pytest tests/test_notebook.py` runs it and checks that the mounted
  code is imported, `/quollity/input` is read-only, the record is the project's, and new experiments keep
  their files in `<repo>/mlruns` (without the setting, MLflow would use `notebooks/mlruns`).
- **One person:** `quollity notebook` started JupyterLab on loopback. Through its API, a kernel imported
  this checkout's code, read `/quollity/input`, and logged a run with a file. The host read the run and the
  file back from the project's record, and the file belonged to the owner, not to a container user.
  Stopping the command removed the container. The test experiments were then deleted.
- **A team:** against a throwaway Postgres and Keycloak started from `deploy/team/compose.yaml` with random
  secrets, and the hub from `deploy/notebooks/compose.yaml`. The test user `member1` signed in through
  Keycloak's login form, which also checks the realm's new redirect URI and PKCE. The hub started their
  container in about 4 seconds. A kernel there imported this checkout's code, from `notebooks/`. The
  repository, `data/` and `/quollity/input` were read-only, and `notebooks/shared` and `notebooks/member1`
  were writable. A file written in `notebooks/member1` was still there after the server was stopped and
  started again. The test stack and its volumes were removed afterwards.

Not checked: a browser (the sign-in was scripted through the same pages), a second member at the same time,
the TLS route through Caddy, another sign-in provider, the refusal of a user name that is not plain, and
anything on a GPU. Logging to MLflow from a team notebook is not built (R18).
