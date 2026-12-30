"""Dry runs show what a job would change, without changing files, statistics, or schedules."""

import importlib
import time

import pytest
from fastapi import HTTPException


def _wait(check):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if result := check():
            return result
        time.sleep(0.02)
    raise AssertionError("timed out")


@pytest.fixture
def folders(tmp_path):
    source, dest = tmp_path / "source", tmp_path / "dest"
    source.mkdir()
    dest.mkdir()
    (source / "new.txt").write_text("hello")
    (dest / "old.txt").write_text("keep me")
    return source, dest


@pytest.fixture
def job(client, auth_headers, folders):
    source, dest = folders
    res = client.post("/api/jobs", headers=auth_headers, json={
        "name": "nightly", "source": f"{source}/", "destination": f"{dest}/", "flags": "-a --delete", "retry_max": 2,
    })
    return res.json()["id"]


def _finished_runs(client, job_id):
    return [r for r in client.get(f"/api/jobs/{job_id}/runs").json() if r["status"] != "running"]


def test_dry_run_lists_changes_without_making_them(client, auth_headers, job, folders):
    res = client.post(f"/api/jobs/{job}/dry-run", headers=auth_headers)
    assert res.json() == {"ok": True, "after": 0}

    run = _wait(lambda: _finished_runs(client, job))[0]
    assert (run["status"], run["dry_run"], run["files_transferred"]) == ("success", 1, 1)
    log = client.get(f"/api/runs/{run['id']}/log").json()["content"]
    assert "new.txt" in log and "*deleting   old.txt" in log
    _, dest = folders
    assert [p.name for p in dest.iterdir()] == ["old.txt"]


def test_dry_run_stays_out_of_job_status_and_statistics(client, auth_headers, job):
    client.post(f"/api/jobs/{job}/dry-run", headers=auth_headers)
    _wait(lambda: _finished_runs(client, job))
    listed = client.get("/api/jobs").json()[0]
    assert (listed["last_status"], listed["last_run"], listed["total_runs"]) == (None, None, 0)
    stats = client.get("/api/stats").json()
    assert stats["total_runs"] == 0 and sum(day["runs"] for day in stats["daily"]) == 0


def test_failed_dry_run_is_not_retried_or_alerted(client, auth_headers, job, folders, rsync_module, monkeypatch):
    alerts = []
    monkeypatch.setattr(rsync_module, "notify_run", lambda *args: alerts.append(args))
    source, _ = folders
    (source / "new.txt").unlink()
    source.rmdir()
    client.post(f"/api/jobs/{job}/dry-run", headers=auth_headers)
    assert _wait(lambda: _finished_runs(client, job))[0]["status"] == "failed"
    _wait(lambda: not client.get("/api/jobs").json()[0]["active"])
    assert alerts == []


def test_a_saved_flag_cannot_turn_a_dry_run_into_a_real_one(rsync_module, folders):
    source, dest = folders
    job = {"source": f"{source}/", "destination": f"{dest}/", "flags": "-a", "custom_flags": "--no-n"}
    assert rsync_module.build_rsync_command(job, True)[1] == "--dry-run"
    with pytest.raises(HTTPException):
        rsync_module.build_rsync_command({**job, "custom_flags": "--"}, True)


@pytest.mark.parametrize("stop", [False, True])
def test_a_run_that_comes_due_during_a_dry_run_starts_after_it(
    client, auth_headers, job, folders, rsync_module, job_runner_module, monkeypatch, stop
):
    real = rsync_module.build_rsync_command
    monkeypatch.setattr(
        rsync_module, "build_rsync_command",
        lambda job, dry_run: ["sleep", "30" if stop else "0.5"] if dry_run else real(job),
    )
    client.post(f"/api/jobs/{job}/dry-run", headers=auth_headers)
    _wait(lambda: client.get(f"/api/jobs/{job}/runs").json())
    assert job_runner_module.enqueue_job(job, "schedule") == "enqueued"
    if stop:
        client.post(f"/api/jobs/{job}/stop", headers=auth_headers)
    runs = _wait(lambda: len(r := _finished_runs(client, job)) == 2 and r)
    assert [(r["dry_run"], r["status"]) for r in runs] == [(0, "success"), (1, "failed" if stop else "success")]
    assert (folders[1] / "new.txt").exists()


def test_interrupted_dry_run_is_not_retried_after_restart(db, job, rsync_module, monkeypatch):
    alerts = []
    monkeypatch.setattr(rsync_module, "notify_run", lambda *args: alerts.append(args))
    db.execute("INSERT INTO job_runs (job_id, status, dry_run) VALUES (?, 'running', 1)", (job,))
    db.commit()
    assert rsync_module.recover_running_jobs() == 0
    assert db.execute("SELECT status FROM job_runs").fetchone()["status"] == "failed"
    assert db.execute("SELECT COUNT(*) FROM pending_retries").fetchone()[0] == 0
    assert alerts == []


def test_readonly_users_cannot_start_a_dry_run(client, auth_headers, job):
    client.post("/api/users", headers=auth_headers,
                json={"username": "viewer", "password": "ViewerPass123", "role": "readonly"})
    client.post("/api/auth/login", json={"username": "viewer", "password": "ViewerPass123"})
    headers = {"X-CSRF-Token": client.get("/api/auth/csrf").json()["csrf_token"]}
    assert client.post(f"/api/jobs/{job}/dry-run", headers=headers).status_code == 403


def test_dry_run_does_not_hide_a_missed_schedule(db, app_ctx, monkeypatch):
    scheduler = importlib.import_module("backend.scheduler")
    missed = []
    monkeypatch.setattr(scheduler, "record_missed_run", lambda job_id, due: missed.append(job_id))
    job_id = db.execute(
        """INSERT INTO jobs (name, source, destination, schedule_cron, schedule_enabled, updated_at)
           VALUES ('nightly', '/a', '/b', '0 0 * * *', 1, '2020-01-01 00:00:00')"""
    ).lastrowid
    db.execute("INSERT OR REPLACE INTO app_state VALUES ('last_alive', datetime('now', '-3 days'))")
    db.execute("INSERT INTO job_runs (job_id, status, dry_run) VALUES (?, 'success', 1)", (job_id,))
    db.commit()
    monkeypatch.setattr(scheduler, "SCHEDULE_GRACE_SECS", 0)
    scheduler.catch_up_schedules()
    assert missed == [job_id]
