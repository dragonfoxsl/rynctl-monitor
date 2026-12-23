"""
APScheduler-based cron scheduling for rsync jobs.
Also manages periodic maintenance tasks (session cleanup).
"""

import logging
from datetime import UTC, datetime, timedelta

from apscheduler.events import EVENT_JOB_MISSED, JobExecutionEvent
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger

from backend.auto_backup import back_up_if_due
from backend.config import RUN_RETENTION_DAYS, SCHEDULE_GRACE_SECS
from backend.database import cleanup_expired_sessions, get_db, prune_old_runs
from backend.job_runner import enqueue_job
from backend.rsync import record_missed_run
from backend.stale import alert_stale_jobs
from backend.time_utils import format_db_timestamp, parse_db_timestamp, utc_now
from backend.validation import build_cron_trigger

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Global scheduler instance
# ---------------------------------------------------------------------------

# Without a grace time, APScheduler drops any run that starts over a second late.
scheduler = BackgroundScheduler(
    job_defaults={"misfire_grace_time": SCHEDULE_GRACE_SECS, "coalesce": True}
)

_JOB_PREFIX = "rsync_job_"


def _on_missed(event: JobExecutionEvent) -> None:
    if event.job_id.startswith(_JOB_PREFIX):
        record_missed_run(int(event.job_id.removeprefix(_JOB_PREFIX)), event.scheduled_run_time)


scheduler.add_listener(_on_missed, EVENT_JOB_MISSED)


def _save_last_alive() -> None:
    conn = get_db()
    try:
        conn.execute(
            "INSERT OR REPLACE INTO app_state (key, value) VALUES ('last_alive', ?)",
            (format_db_timestamp(utc_now()),),
        )
        conn.commit()
    finally:
        conn.close()


def catch_up_schedules() -> None:
    """Handle runs that were due while the app was down: start recent ones, record older ones as missed."""
    now = utc_now()
    conn = get_db()
    try:
        row = conn.execute("SELECT value FROM app_state WHERE key = 'last_alive'").fetchone()
        jobs = conn.execute(
            """SELECT id, schedule_cron, updated_at,
                      (SELECT MAX(started_at) FROM job_runs WHERE job_id = jobs.id AND dry_run = 0) AS last_run
               FROM jobs WHERE schedule_enabled = 1 AND schedule_cron != ''"""
        ).fetchall() if row else []
    finally:
        conn.close()

    for job in jobs:
        # last_alive is up to a minute old after a crash, so a run or an edit can be newer.
        seen = max(filter(None, (row["value"], job["last_run"], job["updated_at"])))
        since = parse_db_timestamp(seen) + timedelta(seconds=1)
        try:
            trigger = build_cron_trigger(job["schedule_cron"])
        except ValueError:
            continue  # Already logged by schedule_job()
        missed = _due_between(trigger, since, now)
        if not missed:
            continue
        if _due_between(trigger, max(since, now - timedelta(seconds=SCHEDULE_GRACE_SECS)), now):
            logger.info("Job %d was due while the app was down, starting it now", job["id"])
            enqueue_job(job["id"], "catch-up")
        else:
            record_missed_run(job["id"], missed)
    _save_last_alive()


def _due_between(trigger, start: datetime, end: datetime) -> datetime | None:
    due = trigger.get_next_fire_time(None, start)
    return due if due and due <= end else None


def next_runs() -> dict[int, str]:
    """Next run time of each scheduled job, as a UTC database timestamp."""
    return {
        int(job.id.removeprefix(_JOB_PREFIX)): format_db_timestamp(job.next_run_time)
        for job in scheduler.get_jobs()
        if job.id.startswith(_JOB_PREFIX) and getattr(job, "next_run_time", None)
    }


def schedule_job(job_id: int, cron_expr: str):
    """Add or replace a cron-triggered rsync job on the scheduler."""
    job_tag = f"{_JOB_PREFIX}{job_id}"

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
    )
    logger.info("Scheduled job %d with cron: %s", job_id, cron_expr)


def unschedule_job(job_id: int):
    """Remove a job's cron schedule."""
    try:
        scheduler.remove_job(f"{_JOB_PREFIX}{job_id}")
        logger.info("Unscheduled job %d", job_id)
    except Exception:
        pass


def load_schedules():
    """Replace rsync schedules with the enabled jobs in the current DB."""
    for job in scheduler.get_jobs():
        if job.id.startswith(_JOB_PREFIX):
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

    # Remember when the app was last running, to spot runs missed while it was down
    scheduler.add_job(_save_last_alive, IntervalTrigger(minutes=1), id="last_alive", replace_existing=True)

    # Checked hourly rather than run daily, so restarts cannot keep postponing them
    for task, name in ((back_up_if_due, "auto_backup"), (alert_stale_jobs, "stale_alerts")):
        scheduler.add_job(task, IntervalTrigger(hours=1), id=name, next_run_time=datetime.now(UTC), replace_existing=True)

    # Daily run/log retention pruning (when configured)
    if RUN_RETENTION_DAYS > 0:
        scheduler.add_job(
            lambda: prune_old_runs(RUN_RETENTION_DAYS),
            IntervalTrigger(hours=24),
            id="run_retention",
            replace_existing=True,
        )
        logger.info("Registered daily run retention task (%d days)", RUN_RETENTION_DAYS)
