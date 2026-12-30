"""
Application configuration loaded from environment variables.
Supports .env file loading for local development.
"""

import logging
import os
import re
from pathlib import Path

logger = logging.getLogger(__name__)

# Load .env file if it exists (development convenience)
_env_file = Path(__file__).resolve().parent.parent / ".env"
if _env_file.exists():
    for line in _env_file.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip("'\""))


# ---------------------------------------------------------------------------
# Server
# ---------------------------------------------------------------------------
PORT = int(os.environ.get("RYNCTL_PORT", 8080))
SECRET = os.environ.get("RYNCTL_SECRET", "").strip()
LOG_LEVEL = os.environ.get("RYNCTL_LOG_LEVEL", "INFO").upper()

# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------
DATA_DIR = os.environ.get("RYNCTL_DATA_DIR", "/data")

# ---------------------------------------------------------------------------
# Security
# ---------------------------------------------------------------------------
ADMIN_PASSWORD = os.environ.get("RYNCTL_ADMIN_PASSWORD", "").strip()
SESSION_EXPIRY_DAYS = int(os.environ.get("RYNCTL_SESSION_DAYS", 7))
MAX_LOGIN_ATTEMPTS = int(os.environ.get("RYNCTL_MAX_LOGIN_ATTEMPTS", 5))
LOCKOUT_MINUTES = int(os.environ.get("RYNCTL_LOCKOUT_MINUTES", 15))
RATE_LIMIT_RPM = int(os.environ.get("RYNCTL_RATE_LIMIT_RPM", 120))
SESSION_COOKIE_MAX_AGE = SESSION_EXPIRY_DAYS * 86400
# Set the Secure attribute on the session cookie (enable when serving over HTTPS)
SECURE_COOKIES = os.environ.get("RYNCTL_SECURE_COOKIES", "false").lower() in ("1", "true", "yes")
BROWSE_ROOTS = [
    str(Path(p).expanduser().resolve())
    for p in os.environ.get("RYNCTL_BROWSE_ROOTS", "").split(",")
    if p.strip()
]

# ---------------------------------------------------------------------------
# Jobs & Notifications
# ---------------------------------------------------------------------------
JOB_TIMEOUT_SECS = int(os.environ.get("RYNCTL_JOB_TIMEOUT", 0))  # 0 = disabled
RUN_RETENTION_DAYS = int(os.environ.get("RYNCTL_RUN_RETENTION_DAYS", 0))  # 0 = keep forever
MAX_CONCURRENT_JOBS = max(int(os.environ.get("RYNCTL_MAX_CONCURRENT_JOBS", 2)), 1)
# A scheduled run that starts late still runs within this window; after it, the run is recorded as missed
SCHEDULE_GRACE_SECS = max(int(os.environ.get("RYNCTL_SCHEDULE_GRACE_MINUTES", 60)), 1) * 60
WEBHOOK_URL = os.environ.get("RYNCTL_WEBHOOK_URL", "").strip()
WEBHOOK_EVENTS = os.environ.get("RYNCTL_WEBHOOK_EVENTS", "").strip().lower() or "failure"  # failure, success, or all

# Chat and email alerts. Each channel is on once its settings are filled in.
NOTIFY_EVENTS = os.environ.get("RYNCTL_NOTIFY_EVENTS", "").strip().lower() or "failure"  # failure, success, or all
SLACK_WEBHOOK_URL = os.environ.get("RYNCTL_SLACK_WEBHOOK_URL", "").strip()
DISCORD_WEBHOOK_URL = os.environ.get("RYNCTL_DISCORD_WEBHOOK_URL", "").strip()
TELEGRAM_BOT_TOKEN = os.environ.get("RYNCTL_TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.environ.get("RYNCTL_TELEGRAM_CHAT_ID", "").strip()
SMTP_HOST = os.environ.get("RYNCTL_SMTP_HOST", "").strip()
SMTP_PORT = int(os.environ.get("RYNCTL_SMTP_PORT") or 587)
SMTP_SECURITY = os.environ.get("RYNCTL_SMTP_SECURITY", "").strip().lower() or "starttls"  # starttls, ssl, or none
SMTP_USER = os.environ.get("RYNCTL_SMTP_USER", "").strip()
SMTP_PASSWORD = os.environ.get("RYNCTL_SMTP_PASSWORD", "")
SMTP_FROM = os.environ.get("RYNCTL_SMTP_FROM", "").strip() or SMTP_USER
EMAIL_TO = [address.strip() for address in os.environ.get("RYNCTL_EMAIL_TO", "").split(",") if address.strip()]
if SMTP_SECURITY not in ("starttls", "ssl", "none"):
    # Guessing here could send the mail password unencrypted.
    raise RuntimeError("RYNCTL_SMTP_SECURITY must be starttls, ssl, or none")

# ---------------------------------------------------------------------------
# Automatic database backups
# ---------------------------------------------------------------------------
BACKUP_KEEP = max(int(os.environ.get("RYNCTL_BACKUP_KEEP") or 7), 0)  # daily copies to keep, 0 = off
BACKUP_DIR = os.environ.get("RYNCTL_BACKUP_DIR", "").strip()  # empty = {DATA_DIR}/backups

# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------
METRICS_ENABLED = os.environ.get("RYNCTL_METRICS", "true").lower() in ("1", "true", "yes")
# Lets a Prometheus server read metrics without a user session
METRICS_TOKEN = os.environ.get("RYNCTL_METRICS_TOKEN", "").strip()



def child_env() -> dict[str, str]:
    """Environment for the programs the app starts, which have no use for its settings and secrets."""
    return {key: value for key, value in os.environ.items() if not key.startswith("RYNCTL_")}


# ---------------------------------------------------------------------------
# Refuse credentials that would make a network-exposed first start unsafe.
# ---------------------------------------------------------------------------
_PLACEHOLDERS = {"admin", "change-me", "change-me-to-a-random-secret"}
if len(SECRET) < 32 or SECRET.lower() in _PLACEHOLDERS or SECRET.lower().startswith("replace-with-"):
    raise RuntimeError("RYNCTL_SECRET must be at least 32 characters and not a placeholder")
if not ADMIN_PASSWORD or ADMIN_PASSWORD.lower() in _PLACEHOLDERS or ADMIN_PASSWORD.lower().startswith("replace-with-"):
    raise RuntimeError("RYNCTL_ADMIN_PASSWORD must be set to a non-placeholder password")
if len(ADMIN_PASSWORD) < 8 or not all(re.search(pattern, ADMIN_PASSWORD) for pattern in (r"[A-Z]", r"[a-z]", r"[0-9]")):
    raise RuntimeError("RYNCTL_ADMIN_PASSWORD must be at least 8 characters with upper, lower, and numeric characters")
