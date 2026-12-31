"""
Shared SSH client settings for jobs, the connection test, and the file browser.
"""

import re

from backend.database import DATA_DIR

KNOWN_HOSTS = DATA_DIR / "known_hosts"

# A server that stops answering ends the connection after about a minute, so the run
# fails, alerts, and retries instead of holding a worker forever.
CONNECT_TIMEOUT_SECS = 30
KEEPALIVE_SECS = 15
KEEPALIVE_MISSES = 4

_SSH_LOCATION = re.compile(r"^[^/:]+:(?!:)")


def ssh_options(connect_timeout: int | None = None) -> list[str]:
    """Options for unattended SSH.

    A new host's key is saved on first use and a changed key is refused. Keys are
    kept in the data directory because the home directory is read-only in Docker;
    a known_hosts file mounted there is still honoured.
    """
    return [
        "-o", "BatchMode=yes",
        "-o", "StrictHostKeyChecking=accept-new",
        "-o", f'UserKnownHostsFile="{KNOWN_HOSTS}" ~/.ssh/known_hosts',
        "-o", f"ConnectTimeout={connect_timeout or CONNECT_TIMEOUT_SECS}",
        "-o", f"ServerAliveInterval={KEEPALIVE_SECS}",
        "-o", f"ServerAliveCountMax={KEEPALIVE_MISSES}",
    ]


def uses_ssh(location: str) -> bool:
    """True for host:path, but not for local paths or rsync daemon (host::module) URLs."""
    return not location.startswith("rsync://") and bool(_SSH_LOCATION.match(location))
