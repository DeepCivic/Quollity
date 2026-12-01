# The team's JupyterHub (decision 66): the upstream hub image, which carries the Node.js proxy the
# hub needs, plus the two plug-ins that make it ours: sign-in through the team's OpenID Connect
# provider (OAuthenticator) and one container per member (DockerSpawner, talking to podman's
# Docker-compatible API). All three BSD-3-Clause.

# JupyterHub 6.2.0. The tag is rebuilt weekly; this is the build of 2026-11-16, the newest at least
# two weeks old on 2026-12-01, pinned by the digest quay.io's tag history gives for it.
FROM quay.io/jupyterhub/jupyterhub:6.2.0@sha256:57905557c2e52e5ecb13d4fbaacea19bc4d4afbb9fed4405c6bc1b582e32e110

# Each the newest release at least two weeks old on 2026-12-01; added with the owner's approval.
RUN python3 -m pip install --no-cache-dir oauthenticator==17.5.0 dockerspawner==14.0.0

COPY jupyterhub_config.py /etc/jupyterhub/jupyterhub_config.py
WORKDIR /srv/jupyterhub
CMD ["jupyterhub", "-f", "/etc/jupyterhub/jupyterhub_config.py"]
