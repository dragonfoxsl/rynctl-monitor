"""
APScheduler-based cron scheduling for rsync jobs.
Also manages periodic maintenance tasks (session cleanup).
"""

import logging

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger

from backend.config import RUN_RETENTION_DAYS
from backend.database import cleanup_expired_sessions, get_db, prune_old_runs
from backend.job_runner import enqueue_job
from backend.validation import build_cron_trigger

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Global scheduler instance
# ---------------------------------------------------------------------------

scheduler = BackgroundScheduler()


def schedule_job(job_id: int, cron_expr: str):
    """Add or replace a cron-triggered rsync job on the scheduler."""
    job_tag = f"rsync_job_{job_id}"

    try:
        scheduler.remove_job(job_tag)
    except Exception:
        pass

    try:
        trigger = build_cron_trigger(cron_expr)
    except ValueError as exc:
        # A bad stored expression must not stop the app or the other schedules.
        logger.error("Job %d not scheduled, invalid cron '%s': %s", job_id, cron_expr, exc)
        return

    scheduler.add_job(
        enqueue_job,
        trigger,
        args=[job_id, "schedule"],
        id=job_tag,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    logger.info("Scheduled job %d with cron: %s", job_id, cron_expr)


def unschedule_job(job_id: int):
    """Remove a job's cron schedule."""
    try:
        scheduler.remove_job(f"rsync_job_{job_id}")
        logger.info("Unscheduled job %d", job_id)
    except Exception:
        pass


def load_schedules():
    """Replace rsync schedules with the enabled jobs in the current DB."""
    for job in scheduler.get_jobs():
        if job.id.startswith("rsync_job_"):
            scheduler.remove_job(job.id)

    conn = get_db()
    try:
        rows = conn.execute(
            "SELECT id, schedule_cron FROM jobs WHERE schedule_enabled = 1 AND schedule_cron != ''"
        ).fetchall()
        for row in rows:
            schedule_job(row["id"], row["schedule_cron"])
        logger.info("Loaded %d scheduled jobs", len(rows))
    finally:
        conn.close()

    # Periodic session cleanup (every hour)
    scheduler.add_job(
        cleanup_expired_sessions,
        IntervalTrigger(hours=1),
        id="session_cleanup",
        replace_existing=True,
    )
    logger.info("Registered hourly session cleanup task")

    # Daily run/log retention pruning (when configured)
    if RUN_RETENTION_DAYS > 0:
        scheduler.add_job(
            lambda: prune_old_runs(RUN_RETENTION_DAYS),
            IntervalTrigger(hours=24),
            id="run_retention",
            replace_existing=True,
        )
        logger.info("Registered daily run retention task (%d days)", RUN_RETENTION_DAYS)
