"""Daily copies of the app's own database, with old ones removed."""

import logging
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

from backend.config import BACKUP_KEEP
from backend.database import BACKUP_DIR, copy_database, get_db
from backend.notifications import notify_backup_failed
from backend.time_utils import utc_now

logger = logging.getLogger(__name__)

INTERVAL = timedelta(days=1)
_NAME = "rynctl_auto_%Y%m%d_%H%M%S.db"
_last_failure_alert: datetime | None = None


def backup_time(path: Path) -> datetime:
    return datetime.strptime(path.name, _NAME).replace(tzinfo=UTC)


def list_backups() -> list[Path]:
    """Automatic backups, oldest first. Other files in the folder are left alone."""
    copies = []
    for path in BACKUP_DIR.glob("rynctl_auto_*.db"):
        try:
            copies.append((backup_time(path), path))
        except ValueError:
            continue
    return [path for _, path in sorted(copies)]


def back_up_if_due() -> None:
    """Copy the database if the newest copy is a day old. Alerts at most once a day if that fails."""
    global _last_failure_alert
    if not BACKUP_KEEP:
        return
    now = utc_now()
    try:
        copies = list_backups()
        if copies and timedelta(0) <= now - backup_time(copies[-1]) < INTERVAL:
            return
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        # Renamed once complete, so a crash cannot leave half a copy that looks finished.
        partial = BACKUP_DIR / "rynctl_auto.partial"
        with closing(get_db()) as source:
            copy_database(source, partial)
        target = partial.rename(BACKUP_DIR / now.strftime(_NAME))
        logger.info("Backed up the database to %s", target)
        for old in list_backups()[:-BACKUP_KEEP]:
            old.unlink()
        _last_failure_alert = None
    except Exception as exc:
        logger.exception("Automatic database backup failed")
        if _last_failure_alert is None or now - _last_failure_alert >= INTERVAL:
            _last_failure_alert = now
            notify_backup_failed(f"{type(exc).__name__}: {exc}")
