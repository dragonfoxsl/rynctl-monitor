"""
rsync command builder and job execution.
Builds CLI commands from job config, runs them in daemon threads,
supports dry runs, automatic retries and notifications.
"""

import logging
import os
import re
import shlex
import signal
import subprocess
import threading
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

from fastapi import HTTPException

from backend.config import JOB_TIMEOUT_SECS, child_env
from backend.database import LOGS_DIR, get_db
from backend.metrics import metrics
from backend.notifications import notify_run
from backend.ssh import ssh_options, uses_ssh
from backend.time_utils import format_db_timestamp, utc_now
from backend.validation import validate_job_payload

logger = logging.getLogger(__name__)

RUN_TIMEOUT_EXIT_CODE = -2
STALE_RUN_EXIT_CODE = -3
STOPPED_RUN_EXIT_CODE = -4
MISSED_RUN_EXIT_CODE = -5
STOP_GRACE_SECS = 10
# rsync prints its totals and final errors last, so the end of the output is enough.
OUTPUT_TAIL_BYTES = 64 * 1024
_ERROR_LINE = re.compile(
    r"^(rsync error: |rsync: |rsync warning: |ssh: |@ERROR|Host key verification failed|kex_exchange|Connection |Timeout, server |.*Permission denied)"
)
_run_lock = threading.Lock()

# Running rsync processes by job id, and the jobs a user has asked to stop.
_active_lock = threading.Lock()
_active: dict[int, subprocess.Popen] = {}
_stop_requests: set[int] = set()


class RetryScheduled(NamedTuple):
    """Returned by run_rsync_job to ask the job runner to re-enqueue a retry."""
    attempt: int
    delay: int


def _signal_group(proc: subprocess.Popen, sig: int) -> None:
    """Signal rsync and the ssh processes it started."""
    try:
        os.killpg(proc.pid, sig)
    except ProcessLookupError:
        pass


def _terminate(job_id: int, proc: subprocess.Popen) -> None:
    """Ask a run to exit, then force it if it is still going after the grace period."""
    _signal_group(proc, signal.SIGTERM)

    def _force():
        with _active_lock:
            if _active.get(job_id) is proc:
                _signal_group(proc, signal.SIGKILL)

    timer = threading.Timer(STOP_GRACE_SECS, _force)
    timer.daemon = True
    timer.start()


def request_stop(job_id: int) -> None:
    """Stop a job's current run, including one whose process has not started yet."""
    with _active_lock:
        _stop_requests.add(job_id)
        proc = _active.get(job_id)
        if proc:
            _terminate(job_id, proc)


def stop_requested(job_id: int) -> bool:
    with _active_lock:
        return job_id in _stop_requests


def clear_stop(job_id: int) -> None:
    with _active_lock:
        _stop_requests.discard(job_id)


def terminate_active_runs() -> None:
    """End every rsync on shutdown so none outlives the app."""
    with _active_lock:
        for proc in _active.values():
            _signal_group(proc, signal.SIGTERM)


def build_rsync_command(job: dict, dry_run: bool = False) -> list[str]:
    """Convert a job dict into an rsync command-line argument list."""
    # Checked again here because saved jobs may predate the current rules, and
    # because a path can become a symlink after the job was saved.
    job = validate_job_payload(dict(job))
    cmd = ["rsync"]
    if dry_run:
        # First, so that no saved flag can turn it into a file name (as "--" would).
        cmd.extend(["--dry-run", "--itemize-changes"])
    cmd.extend(shlex.split(job.get("flags") or "-avh"))

    # --exclude patterns (one per line or comma-separated)
    if job.get("exclude_patterns"):
        for pattern in job["exclude_patterns"].replace(",", "\n").splitlines():
            pattern = pattern.strip()
            if pattern:
                cmd.extend(["--exclude", pattern])

    if job.get("bandwidth_limit"):
        cmd.extend(["--bwlimit", job["bandwidth_limit"]])

    if job.get("custom_flags"):
        cmd.extend(shlex.split(job["custom_flags"]))

    # Always append --stats for metric parsing
    cmd.append("--stats")

    source = job["source"]
    dest = job["destination"]

    if job.get("remote_host"):
        dest = f"{job['remote_host']}:{dest}"

    # Left out for daemon transfers, where -e would make rsync tunnel over SSH.
    if uses_ssh(source) or uses_ssh(dest):
        ssh = ["ssh", *ssh_options()]
        if job.get("ssh_port"):
            ssh.extend(["-p", job["ssh_port"]])
        if job.get("ssh_key"):
            ssh.extend(["-i", job["ssh_key"]])
        cmd.extend(["-e", shlex.join(ssh)])

    cmd.extend([source, dest])
    return cmd


def _parse_size(output: str, label: str) -> int:
    """Read one of rsync's size totals, which -h prints rounded and with a unit, such as 2.15G."""
    m = re.search(rf"{label}:\s+([\d,.]+)([KMGTP]?)", output)
    if not m:
        return 0
    # -hh counts in 1024s but prints the same units, so its totals read 2-11% low.
    return round(float(m.group(1).replace(",", "")) * 1000 ** " KMGTP".index(m.group(2) or " "))


def parse_rsync_stats(output: str) -> dict:
    """Extract transfer statistics from rsync --stats output."""
    stats = {
        "bytes_transferred": _parse_size(output, "Total transferred file size"),
        "files_transferred": 0,
        "total_size": _parse_size(output, "Total file size"),
    }

    m = re.search(r"Number of (?:regular )?files transferred:\s+([\d,]+)", output)
    if m:
        stats["files_transferred"] = int(m.group(1).replace(",", ""))

    return stats


def read_tail(path: Path, limit: int, start: int = 0) -> str:
    """Return up to the last `limit` bytes of a file, ignoring anything before `start`."""
    with open(path, "rb") as f:
        size = f.seek(0, os.SEEK_END)
        f.seek(max(start, size - limit))
        return f.read().decode("utf-8", errors="replace")


def failure_reason(output: str) -> str:
    """Pick the error lines out of rsync's output, which otherwise ends in statistics."""
    lines = list(dict.fromkeys(line.strip() for line in output.splitlines() if _ERROR_LINE.match(line.strip())))
    if not lines:
        return output[-500:].strip()
    # Keep the first errors and rsync's own summary, which comes last.
    if len(lines) > 4:
        lines = [*lines[:3], f"({len(lines) - 4} more)", lines[-1]]
    return "\n".join(line[:300] for line in lines)


def _finish_run(run_id: int, status: str, exit_code: int, error: str | None, stats: dict | None = None) -> dict:
    """Record how a run ended and return its row."""
    stats = stats or {"bytes_transferred": 0, "files_transferred": 0, "total_size": 0}
    conn = get_db()
    try:
        conn.execute(
            """UPDATE job_runs
               SET status = ?, finished_at = datetime('now'), exit_code = ?, error_message = ?,
                   bytes_transferred = ?, files_transferred = ?, total_size = ?
               WHERE id = ?""",
            (status, exit_code, error, stats["bytes_transferred"], stats["files_transferred"],
             stats["total_size"], run_id),
        )
        conn.commit()
        return dict(conn.execute("SELECT * FROM job_runs WHERE id = ?", (run_id,)).fetchone())
    finally:
        conn.close()


def _notify_in_background(failures: list[tuple[dict, dict]]) -> None:
    """Send failure alerts without holding up the caller, which may be app startup."""
    def _send():
        for job, run in failures:
            notify_run(job, run, "failure")

    if failures:
        threading.Thread(target=_send, name="rynctl-alerts", daemon=True).start()


def record_missed_run(job_id: int, due: datetime) -> None:
    """Record a scheduled run that never happened as a failed run, and send the failure alerts."""
    conn = get_db()
    try:
        job = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not job:
            return
        cur = conn.execute(
            """INSERT INTO job_runs (job_id, status, started_at, finished_at, exit_code, error_message)
               VALUES (?, 'failed', ?, ?, ?, ?)""",
            (job_id, *[format_db_timestamp(due)] * 2, MISSED_RUN_EXIT_CODE,
             f"Missed: the app was down or paused at the scheduled time, {due:%Y-%m-%d %H:%M %Z}"),
        )
        conn.commit()
        run = conn.execute("SELECT * FROM job_runs WHERE id = ?", (cur.lastrowid,)).fetchone()
    finally:
        conn.close()
    logger.warning("Job %d missed its scheduled run at %s", job_id, due)
    metrics.inc("rynctl_job_runs_missed")
    _notify_in_background([(dict(job), dict(run))])


def job_has_running_run(job_id: int) -> bool:
    conn = get_db()
    try:
        row = conn.execute(
            "SELECT 1 FROM job_runs WHERE job_id = ? AND status = 'running' LIMIT 1",
            (job_id,),
        ).fetchone()
        return row is not None
    finally:
        conn.close()


def recover_running_jobs() -> int:
    """Mark interrupted running jobs as failed on startup, keeping any retries they have left."""
    conn = get_db()
    try:
        conn.execute(
            """INSERT OR IGNORE INTO pending_retries (job_id, attempt, due_at)
               SELECT j.id, r.attempt + 1, datetime('now', '+' || MAX(j.retry_delay, 0) || ' seconds')
               FROM job_runs r JOIN jobs j ON j.id = r.job_id
               WHERE r.status = 'running' AND r.dry_run = 0 AND r.attempt <= j.retry_max"""
        )
        interrupted = [
            r["id"] for r in conn.execute("SELECT id FROM job_runs WHERE status = 'running' AND dry_run = 0")
        ]
        conn.execute(
            """UPDATE job_runs
               SET status = 'failed',
                   finished_at = datetime('now'),
                   exit_code = ?,
                   error_message = ?
               WHERE status = 'running'""",
            (STALE_RUN_EXIT_CODE, "Marked failed after application restart"),
        )
        conn.commit()
        failures = []
        for run_id in interrupted:
            run = dict(conn.execute("SELECT * FROM job_runs WHERE id = ?", (run_id,)).fetchone())
            job = dict(conn.execute("SELECT * FROM jobs WHERE id = ?", (run["job_id"],)).fetchone())
            failures.append((job, run))
        if failures:
            logger.warning("Recovered %d interrupted running job(s) after startup", len(failures))
        _notify_in_background(failures)
        return len(failures)
    finally:
        conn.close()


def _reserve_job_run(job_id: int, attempt: int, log_path: Path, dry_run: bool):
    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        job = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not job:
            conn.rollback()
            return None, None, "missing"

        running = conn.execute(
            "SELECT id FROM job_runs WHERE job_id = ? AND status = 'running' LIMIT 1",
            (job_id,),
        ).fetchone()
        if running:
            conn.rollback()
            return dict(job), None, "running"

        cur = conn.execute(
            "INSERT INTO job_runs (job_id, status, log_file, attempt, dry_run) VALUES (?, 'running', ?, ?, ?)",
            (job_id, str(log_path), attempt, int(dry_run)),
        )
        conn.execute("DELETE FROM pending_retries WHERE job_id = ?", (job_id,))
        conn.commit()
        return dict(job), cur.lastrowid, "started"
    finally:
        conn.close()


def run_rsync_job(job_id: int, attempt: int = 1, dry_run: bool = False):
    """Execute an rsync job with optional retries, logging, and notifications.

    A dry run only reports what would change, so it is never retried or alerted on."""
    timestamp = utc_now().strftime("%Y%m%d_%H%M%S_%f")
    log_path = LOGS_DIR / f"job_{job_id}_{timestamp}.log"
    with _run_lock:
        job, run_id, state = _reserve_job_run(job_id, attempt, log_path, dry_run)

    if state == "missing":
        logger.warning("Job %d not found, skipping", job_id)
        return "missing"
    if state == "running":
        logger.warning("Job %d is already running, skipping overlapping execution", job_id)
        metrics.inc("rynctl_job_runs_skipped", labels={"reason": "already_running"})
        return "already_running"

    retry_max = 0 if dry_run else job.get("retry_max", 0)
    retry_delay = job.get("retry_delay", 30)
    max_runtime = max(int(job.get("max_runtime") or JOB_TIMEOUT_SECS or 0), 0)

    logger.info("Starting job '%s' (id=%d, attempt=%d)", job.get("name"), job_id, attempt)
    if not dry_run:
        metrics.inc("rynctl_job_runs_started")

    try:
        cmd = build_rsync_command(job, dry_run)
        with open(log_path, "w") as log_f:
            log_f.write(f"Command: {shlex.join(cmd)}\n")
            log_f.write(f"Started: {utc_now().isoformat()}\n")
            log_f.write("Dry run: nothing is changed\n" if dry_run else f"Attempt: {attempt}\n")
            if max_runtime > 0:
                log_f.write(f"Max runtime: {max_runtime}s\n")
            log_f.write("-" * 60 + "\n")
            log_f.flush()
            output_start = log_f.tell()

            # rsync writes straight to the log, so it can be followed while the job runs
            # and a long file list is never held in memory.
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=log_f,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                env=child_env(),
            )
            with _active_lock:
                _active[job_id] = proc
                if job_id in _stop_requests:
                    _terminate(job_id, proc)
            timed_out = False
            try:
                proc.wait(timeout=max_runtime if max_runtime > 0 else None)
            except subprocess.TimeoutExpired:
                timed_out = True
                _signal_group(proc, signal.SIGKILL)
                proc.wait()
            finally:
                with _active_lock:
                    _active.pop(job_id, None)
            stopped = proc.returncode != 0 and stop_requested(job_id)

            output = read_tail(log_path, OUTPUT_TAIL_BYTES, output_start)
            if stopped:
                log_f.write("\nStopped by user\n")
            elif timed_out:
                log_f.write(f"\nTimed out after {max_runtime} second(s)\n")
            log_f.flush()

        rsync_stats = parse_rsync_stats(output)

        if stopped:
            status = "failed"
            exit_code = STOPPED_RUN_EXIT_CODE
            error_msg = "Stopped by user"
        elif timed_out:
            status = "failed"
            exit_code = RUN_TIMEOUT_EXIT_CODE
            error_msg = f"Timed out after {max_runtime} second(s)"
        else:
            exit_code = proc.returncode
            status = "success" if exit_code == 0 else "failed"
            error_msg = failure_reason(output) if exit_code != 0 else None

        run = _finish_run(run_id, status, exit_code, error_msg, rsync_stats)

        if not dry_run:
            metrics.inc("rynctl_job_runs_completed", labels={"status": status})
            metrics.inc("rynctl_bytes_synced", rsync_stats["bytes_transferred"])

        logger.info(
            "Job '%s' (id=%d) %s — %d files, %d bytes",
            job.get("name"), job_id, status,
            rsync_stats["files_transferred"], rsync_stats["bytes_transferred"],
        )

        if stopped or dry_run:
            return None
        if status == "failed":
            notify_run(job, run, "failure")
            # Auto-retry if configured and attempts remain — hand the retry back
            # to the job runner instead of sleeping on the worker thread.
            if attempt <= retry_max:
                logger.info("Scheduling retry %d/%d of job '%s' in %ds", attempt, retry_max, job.get("name"), retry_delay)
                return RetryScheduled(attempt + 1, retry_delay)
        else:
            notify_run(job, run, "success")

    except Exception as exc:
        logger.exception("Unexpected job execution failure for job %d", job_id)
        if not dry_run:
            metrics.inc("rynctl_job_runs_completed", labels={"status": "error"})
        rejected = isinstance(exc, HTTPException)
        error_msg = f"Job settings rejected: {exc.detail}" if rejected else "Unexpected job execution error"

        run = _finish_run(run_id, "failed", -1, error_msg)
        if dry_run:
            return None
        notify_run(job, run, "failure")

        if not rejected and attempt <= retry_max:
            logger.info("Scheduling retry of job %d after exception in %ds", job_id, retry_delay)
            return RetryScheduled(attempt + 1, retry_delay)
