"""Schedules that start late, runs that never happen, and the alerts for both."""

import importlib
import time
from datetime import timedelta

import pytest

DB_TIME = "%Y-%m-%d %H:%M:%S"


@pytest.fixture
def scheduler_module(app_ctx):
    return importlib.import_module("backend.scheduler")


@pytest.fixture
def webhooks(rsync_module, monkeypatch):
    sent = []
    monkeypatch.setattr(rsync_module, "notify_run", lambda job, run, event: sent.append((job["name"], event, run)))
    return sent


@pytest.fixture
def started(scheduler_module, monkeypatch):
    calls = []
    monkeypatch.setattr(scheduler_module, "enqueue_job", lambda job_id, source: calls.append(job_id))
    return calls


def _wait(check):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if result := check():
            return result
        time.sleep(0.02)
    raise AssertionError("timed out")


def _add_job(db, scheduler_module, cron, down_minutes, last_run_minutes=None):
    """A scheduled job in an app that was last running `down_minutes` ago."""
    now = scheduler_module.utc_now()
    job_id = db.execute(
        """INSERT INTO jobs (name, source, destination, schedule_cron, schedule_enabled, updated_at)
           VALUES ('nightly', '/a', '/b', ?, 1, '2020-01-01 00:00:00')""", (cron,)
    ).lastrowid
    db.execute("INSERT OR REPLACE INTO app_state VALUES ('last_alive', ?)",
               ((now - timedelta(minutes=down_minutes)).strftime(DB_TIME),))
    if last_run_minutes is not None:
        db.execute("INSERT INTO job_runs (job_id, status, started_at) VALUES (?, 'success', ?)",
                   (job_id, (now - timedelta(minutes=last_run_minutes)).strftime(DB_TIME)))
    db.commit()
    return job_id


def _cron(scheduler_module, minutes_ago):
    due = scheduler_module.utc_now().astimezone(scheduler_module.scheduler.timezone) - timedelta(minutes=minutes_ago)
    return f"{due.minute} {due.hour} * * *"


def test_recently_missed_run_starts_on_startup(db, scheduler_module, started):
    job_id = _add_job(db, scheduler_module, _cron(scheduler_module, 20), down_minutes=40)
    scheduler_module.catch_up_schedules()
    assert started == [job_id]
    # The restart is now accounted for, so a second one does not run it again.
    scheduler_module.catch_up_schedules()
    assert started == [job_id]


def test_long_missed_run_is_recorded_and_alerts(db, scheduler_module, started, webhooks):
    job_id = _add_job(db, scheduler_module, _cron(scheduler_module, 180), down_minutes=300)
    scheduler_module.catch_up_schedules()
    assert started == []
    run = db.execute("SELECT * FROM job_runs WHERE job_id = ?", (job_id,)).fetchone()
    assert (run["status"], run["exit_code"]) == ("failed", -5)
    assert run["error_message"].startswith("Missed: ")
    assert _wait(lambda: [w[:2] for w in webhooks]) == [("nightly", "failure")]


@pytest.mark.parametrize("due, down, last_run", [(20, 10, None), (20, 40, 19)], ids=["not due", "already ran"])
def test_nothing_is_caught_up_without_a_missed_run(db, scheduler_module, started, due, down, last_run):
    _add_job(db, scheduler_module, _cron(scheduler_module, due), down, last_run)
    scheduler_module.catch_up_schedules()
    assert started == []


def test_late_schedules_have_a_grace_time_and_report_expiry(db, scheduler_module, webhooks):
    job_id = _add_job(db, scheduler_module, "0 3 * * *", down_minutes=1)
    scheduler_module.schedule_job(job_id, "0 3 * * *")
    job = scheduler_module.scheduler.get_job(f"rsync_job_{job_id}")
    assert job.misfire_grace_time == 3600

    # Overdue by more than the grace time, as after a suspended laptop or VM.
    job.modify(next_run_time=scheduler_module.utc_now() - timedelta(hours=2))
    run = _wait(lambda: db.execute("SELECT * FROM job_runs WHERE job_id = ?", (job_id,)).fetchone())
    assert run["exit_code"] == -5


def test_rejected_and_interrupted_runs_send_the_failure_webhook(db, rsync_module, webhooks):
    job_id = db.execute(
        "INSERT INTO jobs (name, source, destination, flags) VALUES ('old', '/a', '/b', '-e sh')").lastrowid
    db.commit()
    rsync_module.run_rsync_job(job_id)
    assert webhooks[0][:2] == ("old", "failure")
    assert "Job settings rejected" in webhooks[0][2]["error_message"]
    assert webhooks[0][2]["finished_at"]

    db.execute("INSERT INTO job_runs (job_id, status) VALUES (?, 'running')", (job_id,))
    db.commit()
    assert rsync_module.recover_running_jobs() == 1
    _wait(lambda: len(webhooks) == 2)
    assert webhooks[1][2]["exit_code"] == -3


def test_log_can_be_followed_and_large_output_keeps_its_stats(client, auth_headers, db, rsync_module, monkeypatch, tmp_path):
    gate = tmp_path / "gate"
    script = f"""echo first line; while [ ! -e {gate} ]; do sleep 0.05; done
        seq 1 40000; echo 'Total transferred file size: 1,234 bytes'"""
    monkeypatch.setattr(rsync_module, "build_rsync_command", lambda _job, _dry_run: ["sh", "-c", script])
    job_id = db.execute("INSERT INTO jobs (name, source, destination) VALUES ('j', '/a', '/b')").lastrowid
    db.commit()
    client.post(f"/api/jobs/{job_id}/run", headers=auth_headers)

    def latest():
        return (client.get(f"/api/jobs/{job_id}/runs").json() or [None])[0]
    run = _wait(latest)
    _wait(lambda: "first line" in client.get(f"/api/runs/{run['id']}/log").json()["content"])
    assert latest()["status"] == "running"

    gate.touch()
    _wait(lambda: latest()["status"] == "success")
    assert latest()["bytes_transferred"] == 1234
    log = client.get(f"/api/runs/{run['id']}/log").json()["content"]
    assert len(log) <= 50_000 and log.endswith("1,234 bytes\n")


def test_failure_reason_prefers_errors_over_statistics(rsync_module):
    output = 'rsync: [sender] link_stat "/nope" failed: No such file or directory (2)\n\nNumber of files: 0\n' \
        + "statistics\n" * 80 + "rsync error: some files/attrs were not transferred (code 23) at main.c(1338)\n"
    reason = rsync_module.failure_reason(output)
    assert reason.splitlines() == [
        'rsync: [sender] link_stat "/nope" failed: No such file or directory (2)',
        "rsync error: some files/attrs were not transferred (code 23) at main.c(1338)",
    ]
    assert rsync_module.failure_reason("something else\n") == "something else"
