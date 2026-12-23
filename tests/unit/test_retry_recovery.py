"""Pending retries survive a restart."""

import time

import pytest


@pytest.fixture
def make_job(db):
    def _make(retry_max=2, retry_delay=0):
        cur = db.execute(
            "INSERT INTO jobs (name, source, destination, retry_max, retry_delay) VALUES ('j', '/nope', '/tmp/dst', ?, ?)",
            (retry_max, retry_delay),
        )
        db.commit()
        return cur.lastrowid
    return _make


def _attempts(db, job_id):
    return [r["attempt"] for r in db.execute(
        "SELECT attempt FROM job_runs WHERE job_id = ? AND status != 'running' ORDER BY id", (job_id,)
    )]


def _pending(db):
    return [tuple(r) for r in db.execute("SELECT job_id, attempt FROM pending_retries")]


def _wait_for(check):
    deadline = time.monotonic() + 8
    while not check():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.05)


def _forget_in_memory(job_runner):
    """What a restart does to the runner's own state."""
    with job_runner._lock:
        for timer in job_runner._retry_timers.values():
            timer.cancel()
        job_runner._retry_timers.clear()
        job_runner._queued_job_ids.clear()


def test_waiting_retry_runs_after_restart(db, make_job, job_runner_module):
    job_id = make_job(retry_max=1, retry_delay=60)
    job_runner_module.enqueue_job(job_id)
    _wait_for(lambda: _pending(db) == [(job_id, 2)])
    _forget_in_memory(job_runner_module)
    db.execute("UPDATE pending_retries SET due_at = '2020-01-01 00:00:00'")
    db.commit()

    job_runner_module.load_retries()
    _wait_for(lambda: _attempts(db, job_id) == [1, 2])
    assert _pending(db) == []


def test_restart_keeps_the_remaining_delay(db, make_job, job_runner_module):
    job_id = make_job(retry_delay=60)
    job_runner_module.enqueue_job(job_id)
    _wait_for(lambda: _pending(db))
    _forget_in_memory(job_runner_module)

    job_runner_module.load_retries()
    assert 50 < job_runner_module._retry_timers[job_id].interval <= 60
    assert job_runner_module.enqueue_job(job_id) == "queued"
    assert job_runner_module.stop_job(job_id) == "cancelled"
    assert _pending(db) == []


@pytest.mark.parametrize("attempt, expected", [(1, 2), (2, 3), (3, None)])
def test_interrupted_run_keeps_its_remaining_retries(db, make_job, rsync_module, attempt, expected):
    job_id = make_job(retry_max=2)
    db.execute("INSERT INTO job_runs (job_id, status, attempt) VALUES (?, 'running', ?)", (job_id, attempt))
    db.commit()
    rsync_module.recover_running_jobs()
    assert _pending(db) == ([(job_id, expected)] if expected else [])


@pytest.mark.parametrize("retry_max", [0, 1, 2])
def test_max_retries_counts_retries_only(db, make_job, job_runner_module, retry_max):
    job_id = make_job(retry_max=retry_max)
    job_runner_module.enqueue_job(job_id)
    _wait_for(lambda: not job_runner_module.queued_jobs())
    assert _attempts(db, job_id) == list(range(1, retry_max + 2))


def test_restore_drops_retries_saved_in_the_backup(client, auth_headers, db, make_job):
    job_id = make_job()
    db.execute("INSERT INTO pending_retries VALUES (?, 2, '2020-01-01 00:00:00')", (job_id,))
    db.commit()
    backup = client.get("/api/backup/download").content
    db.close()
    res = client.post("/api/backup/restore", files={"file": ("b.db", backup)}, headers=auth_headers)
    assert res.status_code == 200, res.text
    from backend.database import get_db
    conn = get_db()
    assert _pending(conn) == []
    conn.close()
