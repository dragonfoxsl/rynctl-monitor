"""Jobs that have gone too long without a successful run, and the alerts about them."""

import logging
import sqlite3
from contextlib import closing

from backend.database import get_db
from backend.notifications import notify_stale

logger = logging.getLogger(__name__)


def stale_jobs(conn: sqlite3.Connection) -> list[dict]:
    """Jobs past their "no successful run" limit, counted from creation until one succeeds."""
    rows = conn.execute(
        """SELECT * FROM (
               SELECT jobs.*, (SELECT MAX(finished_at) FROM job_runs
                               WHERE job_id = jobs.id AND status = 'success' AND dry_run = 0) AS last_success
               FROM jobs WHERE alert_after_days > 0)
           WHERE COALESCE(last_success, created_at) <= datetime('now', '-' || alert_after_days || ' days')"""
    ).fetchall()
    return [dict(row) for row in rows]


def alert_stale_jobs() -> None:
    """Alert once when a job goes past its limit, and again each time that long passes."""
    with closing(get_db()) as conn:
        due = []
        for job in stale_jobs(conn):
            # The success test re-arms the alert for a job that recovered and went quiet again.
            claimed = conn.execute(
                """UPDATE jobs SET stale_alerted_at = datetime('now')
                   WHERE id = ? AND (stale_alerted_at IS NULL OR stale_alerted_at < ?
                       OR stale_alerted_at <= datetime('now', '-' || alert_after_days || ' days'))""",
                (job["id"], job["last_success"] or ""),
            )
            if claimed.rowcount:
                due.append(job)
        conn.commit()
    for job in due:
        logger.warning("Job %d has had no successful run for %d day(s)", job["id"], job["alert_after_days"])
        notify_stale(job, job["last_success"])
