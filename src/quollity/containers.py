"""How this project reaches podman. Core (decision 38), so a pack's tool servers and the notebook
image (decision 66) share it without core importing a pack."""

from __future__ import annotations

import os
import shlex
from pathlib import Path


def podman() -> list[str]:
    """The host's podman. Inside a Flatpak sandbox (VSCodium's terminal) the sandbox's own
    podman cannot start, so the host's is reached through flatpak-spawn. QUOLLITY_PODMAN
    overrides both."""
    if os.environ.get("QUOLLITY_PODMAN"):
        return shlex.split(os.environ["QUOLLITY_PODMAN"])
    if Path("/.flatpak-info").exists():
        return ["flatpak-spawn", "--host", "podman"]
    return ["podman"]
