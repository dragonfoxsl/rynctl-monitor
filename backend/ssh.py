"""
Shared SSH client settings for jobs, the connection test, and the file browser.
"""

import re

from backend.database import DATA_DIR

KNOWN_HOSTS = DATA_DIR / "known_hosts"

_SSH_LOCATION = re.compile(r"^[^/:]+:(?!:)")


def ssh_options() -> list[str]:
    """Options for unattended SSH.

    A new host's key is saved on first use and a changed key is refused. Keys are
    kept in the data directory because the home directory is read-only in Docker;
    a known_hosts file mounted there is still honoured.
    """
    return [
        "-o", "BatchMode=yes",
        "-o", "StrictHostKeyChecking=accept-new",
        "-o", f'UserKnownHostsFile="{KNOWN_HOSTS}" ~/.ssh/known_hosts',
    ]


def uses_ssh(location: str) -> bool:
    """True for host:path, but not for local paths or rsync daemon (host::module) URLs."""
    return not location.startswith("rsync://") and bool(_SSH_LOCATION.match(location))
