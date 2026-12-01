"""The team's JupyterHub (decision 66). Read by the hub inside deploy/notebooks/hub.Containerfile.

Every member signs in through the team's OpenID Connect provider and gets their own container of
the notebook image, laid out as `quollity notebook` lays it out for one person
(src/quollity/notebook.py), except that the repository is read-only and the notebooks folder is
split:

    <repo>                       read-only, at its own path
    <repo>/notebooks/shared      the team's shared folder, a folder in the repository (read-write)
    <repo>/notebooks/<member>    the member's own, a podman volume kept between sessions
                                 (SageMaker's private space, Kaggle's /kaggle/working)
    /quollity/input              <repo>/data, read-only
    /root/.cache/huggingface     the server's model cache, shared

Settings come from the environment (deploy/notebooks/compose.yaml) and none has a default that
could be wrong for a team.
"""

import json
import re
import os
import urllib.request

from dockerspawner import DockerSpawner
from jupyterhub.utils import random_port

c = get_config()  # noqa: F821 - supplied by JupyterHub when it reads this file


def _env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise SystemExit(f"jupyterhub_config.py: set {name} (docs/notebooks.md)")
    return value


REPO = _env("QUOLLITY_REPO").rstrip("/")
URL = _env("QUOLLITY_NOTEBOOKS_URL").rstrip("/")
ISSUER = _env("QUOLLITY_OIDC_ISSUER").rstrip("/")

# The hub and its proxy on loopback only, on ports beside the team's other services (4180 MLflow,
# 4181 the surface). Other machines come in through Caddy (compose.tls.yaml).
c.JupyterHub.bind_url = "http://127.0.0.1:4182"
c.JupyterHub.hub_bind_url = "http://127.0.0.1:4183"
c.ConfigurableHTTPProxy.api_url = "http://127.0.0.1:4184"
c.JupyterHub.db_url = "sqlite:////srv/jupyterhub/jupyterhub.sqlite"
c.JupyterHub.cookie_secret_file = "/srv/jupyterhub/jupyterhub_cookie_secret"

# --- sign-in -------------------------------------------------------------------------------------
# Any OpenID Connect provider (decision 56): the endpoints come from its discovery document, read
# once at start. If the provider is not answering yet the hub exits and compose restarts it.
with urllib.request.urlopen(f"{ISSUER}/.well-known/openid-configuration", timeout=10) as r:
    discovery = json.load(r)

c.JupyterHub.authenticator_class = "generic-oauth"
c.GenericOAuthenticator.client_id = os.environ.get("QUOLLITY_OIDC_CLIENT_ID", "quollity")
c.GenericOAuthenticator.client_secret = _env("QUOLLITY_OIDC_CLIENT_SECRET")
c.GenericOAuthenticator.oauth_callback_url = f"{URL}/hub/oauth_callback"
c.GenericOAuthenticator.authorize_url = discovery["authorization_endpoint"]
c.GenericOAuthenticator.token_url = discovery["token_endpoint"]
c.GenericOAuthenticator.userdata_url = discovery["userinfo_endpoint"]
c.GenericOAuthenticator.scope = ["openid", "profile", "email"]
# The name the surface and MLflow credit a run to (decision 57), so one person is one name everywhere.
c.GenericOAuthenticator.username_claim = "preferred_username"
c.GenericOAuthenticator.login_service = "your team sign-in"
# Whoever the provider signs in is a member, as on the surface. Who may sign in at all is the
# provider's to decide (its users, or a client scope), not this file's.
c.GenericOAuthenticator.allow_all = True


# --- one container per member -----------------------------------------------------------------------
class HostNetworkSpawner(DockerSpawner):
    """DockerSpawner on the host's network, as every team service here runs (deploy/team/compose.yaml).

    Containers on the host network share its ports, so each server gets a free one, and the hub
    reaches it on loopback; DockerSpawner's own docs give this override for network_mode=host.
    """

    async def start(self):
        self.port = random_port()
        return await super().start()

    async def get_ip_and_port(self):
        return "127.0.0.1", self.port


MEMBER_NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")


def make_mount_points(spawner):
    """Create notebooks/shared and notebooks/<member> on the server before the container starts.

    A member's folder is mounted inside the read-only repository, where podman cannot create the
    empty folder it mounts onto ("mkdir ...: Read-only file system"), so it must already exist. The
    name becomes a path on the server, so only a plain one is accepted.
    """
    name = spawner.user.name
    if not MEMBER_NAME.fullmatch(name) or ".." in name:
        raise ValueError(f"user name {name!r} cannot be a folder name; ask the sign-in provider's admin")
    for folder in ("shared", name):
        os.makedirs(f"{REPO}/notebooks/{folder}", exist_ok=True)


c.Spawner.pre_spawn_hook = make_mount_points
c.JupyterHub.spawner_class = HostNetworkSpawner
c.DockerSpawner.image = _env("QUOLLITY_NOTEBOOK_IMAGE")  # the tag `quollity notebook build` prints
c.DockerSpawner.network_name = "host"
# True only so DockerSpawner adds no port mapping, which the host network refuses ("host"
# network_mode is incompatible with port_bindings); the address itself comes from get_ip_and_port.
c.DockerSpawner.use_internal_ip = True
c.DockerSpawner.ip = "127.0.0.1"
c.DockerSpawner.pull_policy = "never"  # a localhost/ image built on this server; nothing to pull
c.DockerSpawner.remove = True  # the container goes when the server stops; the member's volume stays
c.DockerSpawner.cmd = ["jupyterhub-singleuser", "--allow-root"]
c.DockerSpawner.notebook_dir = f"{REPO}/notebooks"
# Start inside the repository, as `quollity notebook` does, so a console or terminal opened outside
# any notebook still finds it and a run records its commit; the image's own WORKDIR is /app.
c.DockerSpawner.extra_create_kwargs = {"working_dir": f"{REPO}/notebooks"}
c.DockerSpawner.volumes = {
    REPO: {"bind": REPO, "mode": "ro"},
    f"{REPO}/data": {"bind": "/quollity/input", "mode": "ro"},
    f"{REPO}/notebooks/shared": {"bind": f"{REPO}/notebooks/shared", "mode": "rw"},
    "quollity-notebook-{username}": {"bind": REPO + "/notebooks/{username}", "mode": "rw"},
    _env("QUOLLITY_HF_CACHE"): {"bind": "/root/.cache/huggingface", "mode": "rw"},
}
# label=disable: relabelling (:z) would rewrite SELinux contexts on the whole repository
# (src/quollity/eval/tools.py gives the same reason).
c.DockerSpawner.extra_host_config = {"security_opt": ["label=disable"]}
c.DockerSpawner.environment = {
    "PYTHONPATH": f"{REPO}/src",
    # The repository is read-only here, so its SQLite record cannot be written: runs go to the team
    # server. Signing a notebook in to it is backlog R18; until then a run from a notebook is refused.
    "MLFLOW_TRACKING_URI": os.environ.get("QUOLLITY_MLFLOW_URL", "http://127.0.0.1:4180"),
}
c.Spawner.http_timeout = 120  # the first start of a large image can be slow
