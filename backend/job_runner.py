"""
Centralized in-process job runner.
Routes and schedulers enqueue jobs here instead of spawning ad hoc threads.
"""

import logging
import queue
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import timedelta

from backend.config import MAX_CONCURRENT_JOBS
from backend.database import get_db
from backend.rsync import (
    RetryScheduled,
    clear_stop,
    job_has_running_run,
    request_stop,
    run_rsync_job,
    stop_requested,
    terminate_active_runs,
)
from backend.time_utils import format_db_timestamp, parse_db_timestamp, utc_now

logger = logging.getLogger(__name__)

DRY_RUN = "dry-run"

# Queue items are (job_id, source, attempt). job_id == -1 is the shutdown sentinel.
_queue: queue.Queue[tuple[int, str, int]] = queue.Queue()
_queued_job_ids: set[int] = set()
_running_job_ids: set[int] = set()
_retry_timers: dict[int, threading.Timer] = {}
_dry_run_job_ids: set[int] = set()
# Real runs that came due during a dry run of the same job, with what triggered them.
_after_dry_run: dict[int, str] = {}
_lock = threading.RLock()
_stop_event = threading.Event()
_worker_threads: list[threading.Thread] = []


def start_runner():
    with _lock:
        if any(thread.is_alive() for thread in _worker_threads):
            return
        _stop_event.clear()
        # More than one worker, so a stuck transfer does not hold up every other job.
        _worker_threads[:] = [
            threading.Thread(target=_worker_loop, name=f"rynctl-job-runner-{n}", daemon=True)
            for n in range(MAX_CONCURRENT_JOBS)
        ]
        for thread in _worker_threads:
            thread.start()
        logger.info("Job runner started with %d worker(s)", len(_worker_threads))


def workers_alive() -> bool:
    """True while every worker thread is running."""
    return bool(_worker_threads) and all(thread.is_alive() for thread in _worker_threads)


def stop_runner():
    _stop_event.set()
    terminate_active_runs()
    for _ in _worker_threads:
        _queue.put((-1, "shutdown", 1))
    deadline = time.monotonic() + 5
    for thread in _worker_threads:
        thread.join(timeout=max(deadline - time.monotonic(), 0))
    logger.info("Job runner stopped")


def enqueue_job(job_id: int, source: str = "manual", attempt: int = 1) -> str:
    """Queue a job once. The source "dry-run" only reports what a run would change."""
    with _lock:
        if job_id in _dry_run_job_ids and source != DRY_RUN:
            # A dry run must not make a scheduled backup disappear.
            _after_dry_run[job_id] = source
            return "enqueued"
        if job_has_running_run(job_id):
            return "running"
        if job_id in _queued_job_ids:
            return "queued"
        _queued_job_ids.add(job_id)
        if source == DRY_RUN:
            _dry_run_job_ids.add(job_id)
        _queue.put((job_id, source, attempt))
        return "enqueued"


def _release(job_id: int) -> None:
    """Free a job for its next run, starting one that was waiting for a dry run to end."""
    _queued_job_ids.discard(job_id)
    _dry_run_job_ids.discard(job_id)
    waiting = _after_dry_run.pop(job_id, None)
    if waiting:
        enqueue_job(job_id, waiting)


def _remove_from_queue(job_id: int) -> bool:
    with _queue.mutex:
        for item in _queue.queue:
            if item[0] == job_id:
                _queue.queue.remove(item)
                _queue.unfinished_tasks -= 1
                return True
    return False


def stop_job(job_id: int) -> str:
    """Stop a running job, or cancel one that is queued or waiting to retry."""
    with _lock:
        if job_id in _running_job_ids:
            request_stop(job_id)
            return "stopping"
        timer = _retry_timers.pop(job_id, None)
        if timer:
            timer.cancel()
        if timer or _remove_from_queue(job_id):
            _forget_retry(job_id)
            _release(job_id)
            return "cancelled"
        # A worker has dequeued the job but not marked it running yet.
        if job_id in _queued_job_ids:
            request_stop(job_id)
            return "stopping"
        return "idle"


def queued_jobs() -> list[int]:
    with _lock:
        return sorted(_queued_job_ids)


@contextmanager
def idle_runner_boundary():
    """Block new enqueues while an idle runner is being reconfigured."""
    _lock.acquire()
    try:
        yield not _queued_job_ids
    finally:
        _lock.release()


def reserve_job_deletion(job_id: int) -> bool:
    """Atomically block enqueue while a job is being deleted."""
    with _lock:
        if job_id in _queued_job_ids:
            return False
        _queued_job_ids.add(job_id)
        return True


def release_job_deletion(job_id: int) -> None:
    with _lock:
        _queued_job_ids.discard(job_id)


def _save_retry(job_id: int, attempt: int, delay: int) -> None:
    due_at = format_db_timestamp(utc_now() + timedelta(seconds=max(delay, 0)))
    conn = get_db()
    try:
        conn.execute(
            "INSERT OR REPLACE INTO pending_retries (job_id, attempt, due_at) VALUES (?, ?, ?)",
            (job_id, attempt, due_at),
        )
        conn.commit()
    except sqlite3.Error:
        # The in-memory timer still runs; only surviving a restart is lost.
        logger.exception("Could not save the pending retry of job %d", job_id)
    finally:
        conn.close()


def _forget_retry(job_id: int) -> None:
    conn = get_db()
    try:
        conn.execute("DELETE FROM pending_retries WHERE job_id = ?", (job_id,))
        conn.commit()
    finally:
        conn.close()


def load_retries() -> None:
    """Resume retries that were waiting when the app last stopped."""
    conn = get_db()
    try:
        rows = conn.execute("SELECT job_id, attempt, due_at FROM pending_retries").fetchall()
    finally:
        conn.close()
    for row in rows:
        delay = (parse_db_timestamp(row["due_at"]) - utc_now()).total_seconds()
        with _lock:
            _queued_job_ids.add(row["job_id"])
            _start_retry_timer(row["job_id"], row["attempt"], delay)
    if rows:
        logger.info("Resumed %d pending retry(ies)", len(rows))


def _schedule_retry(job_id: int, attempt: int, delay: int):
    """Save a reserved retry and queue it after a delay, without blocking the worker."""
    _save_retry(job_id, attempt, delay)
    _start_retry_timer(job_id, attempt, delay)


def _start_retry_timer(job_id: int, attempt: int, delay: float):
    def _fire():
        with _lock:
            # Gone from the table means stop_job() cancelled it first.
            if _retry_timers.pop(job_id, None) is None:
                return
            if _stop_event.is_set():
                _queued_job_ids.discard(job_id)
                return
            _queue.put((job_id, "retry", attempt))
        logger.info("Queued retry of job %d (attempt %d)", job_id, attempt)

    timer = threading.Timer(max(delay, 0), _fire)
    timer.daemon = True
    with _lock:
        _retry_timers[job_id] = timer
        timer.start()


def _worker_loop():
    while not _stop_event.is_set():
        job_id, source, attempt = _queue.get()
        if job_id == -1:
            _queue.task_done()
            continue

        retry = None
        with _lock:
            _running_job_ids.add(job_id)
        try:
            logger.info("Dequeued job %d from %s trigger (attempt %d)", job_id, source, attempt)
            retry = run_rsync_job(job_id, attempt, dry_run=source == DRY_RUN)
        except Exception:
            logger.exception("Unhandled job runner exception for job %d", job_id)
        finally:
            with _lock:
                _running_job_ids.discard(job_id)
                if isinstance(retry, RetryScheduled) and not stop_requested(job_id):
                    _schedule_retry(job_id, retry.attempt, retry.delay)
                else:
                    clear_stop(job_id)
                    _release(job_id)
            _queue.task_done()
