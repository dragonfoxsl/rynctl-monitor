"""Jobs that quietly stopped succeeding, and automatic copies of the app's database."""

import importlib
import sqlite3
import stat
from contextlib import closing
from datetime import timedelta

import pytest


@pytest.fixture
def stale(app_ctx, monkeypatch):
    module = importlib.import_module("backend.stale")
    module.sent = []
    monkeypatch.setattr(module, "notify_stale", lambda job, last: module.sent.append((job["name"], last)))
    return module


def _job(db, days, created="-10 days"):
    job_id = db.execute(
        """INSERT INTO jobs (name, source, destination, alert_after_days, created_at)
           VALUES ('nightly', '/a', '/b', ?, datetime('now', ?))""", (days, created)
    ).lastrowid
    db.commit()
    return job_id


def _run(db, job_id, age, status="success", dry_run=0):
    db.execute(
        "INSERT INTO job_runs (job_id, status, finished_at, dry_run) VALUES (?, ?, datetime('now', ?), ?)",
        (job_id, status, age, dry_run),
    )
    db.commit()


def test_alerts_once_until_the_job_recovers_and_goes_quiet_again(db, stale):
    job_id = _job(db, 3)
    _run(db, job_id, "-4 days")
    _run(db, job_id, "-1 hour", status="failed")
    _run(db, job_id, "-1 hour", dry_run=1)
    stale.alert_stale_jobs()
    stale.alert_stale_jobs()
    assert len(stale.sent) == 1 and stale.sent[0][1]

    # It alerted long ago, succeeded after that, and is now past its limit again.
    db.execute("UPDATE jobs SET stale_alerted_at = datetime('now', '-5 days')")
    db.commit()
    stale.alert_stale_jobs()
    assert len(stale.sent) == 2


def test_repeats_each_time_the_limit_passes_again(db, stale):
    _job(db, 3)
    stale.alert_stale_jobs()
    db.execute("UPDATE jobs SET stale_alerted_at = datetime('now', '-3 days')")
    db.commit()
    stale.alert_stale_jobs()
    assert stale.sent == [("nightly", None)] * 2


@pytest.mark.parametrize("days, created, success", [(0, "-10 days", None), (3, "-1 day", None), (3, "-10 days", "-2 days")])
def test_no_alert_when_off_new_or_recently_successful(db, stale, client, auth_headers, days, created, success):
    job_id = _job(db, days, created)
    if success:
        _run(db, job_id, success)
    stale.alert_stale_jobs()
    assert stale.sent == []
    assert client.get("/api/jobs").json()[0]["stale"] is False


def test_limit_is_saved_exported_and_imported(client, auth_headers, db):
    res = client.post("/api/jobs", headers=auth_headers, json={
        "name": "weekly", "source": "/a", "destination": "/b", "alert_after_days": 8,
    })
    assert res.json()["alert_after_days"] == 8
    exported = client.get("/api/jobs/export").json()
    client.delete(f"/api/jobs/{res.json()['id']}", headers=auth_headers)
    assert client.post("/api/jobs/import", headers=auth_headers, json=exported).json()["created"] == 1
    job = client.get("/api/jobs").json()[0]
    assert job["alert_after_days"] == 8
    client.put(f"/api/jobs/{job['id']}", headers=auth_headers, json={"alert_after_days": 0})
    assert client.get("/api/jobs").json()[0]["alert_after_days"] == 0


def test_retention_keeps_the_last_success(db, app_ctx, stale):
    job_id = _job(db, 90, "-200 days")
    _run(db, job_id, "-80 days")
    _run(db, job_id, "-60 days")
    _run(db, job_id, "-50 days", dry_run=1)
    assert app_ctx["database"].prune_old_runs(30) == 2
    stale.alert_stale_jobs()
    assert stale.sent == []


@pytest.fixture
def backups(app_ctx, monkeypatch):
    module = importlib.import_module("backend.auto_backup")
    monkeypatch.setattr(module, "BACKUP_KEEP", 7)
    module.sent = []
    monkeypatch.setattr(module, "notify_backup_failed", module.sent.append)
    return module


def _at(backups, monkeypatch, **offset):
    now = importlib.import_module("backend.time_utils").utc_now() + timedelta(**offset)
    monkeypatch.setattr(backups, "utc_now", lambda: now)
    backups.back_up_if_due()


def test_daily_copies_are_complete_private_and_pruned(backups, db, monkeypatch):
    _job(db, 0)
    monkeypatch.setattr(backups, "BACKUP_KEEP", 2)
    mine = backups.BACKUP_DIR
    mine.mkdir(exist_ok=True)
    (mine / "rynctl_auto_mine.db").write_text("not made by the app")
    for hours in (0, 23, 25, 50):
        _at(backups, monkeypatch, hours=hours)
    copies = backups.list_backups()
    assert len(copies) == 2 and len(list(mine.iterdir())) == 3
    assert stat.S_IMODE(copies[-1].stat().st_mode) == 0o600
    with closing(sqlite3.connect(copies[-1])) as conn:
        assert conn.execute("SELECT name FROM jobs").fetchone() == ("nightly",)


def test_failed_backup_alerts_once_a_day(backups, monkeypatch, tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("")
    monkeypatch.setattr(backups, "BACKUP_DIR", blocker / "backups")
    for hours in (0, 1, 25):
        _at(backups, monkeypatch, hours=hours)
    assert len(backups.sent) == 2


def test_backups_can_be_turned_off(backups, monkeypatch):
    monkeypatch.setattr(backups, "BACKUP_KEEP", 0)
    _at(backups, monkeypatch)
    assert backups.list_backups() == []


def test_automatic_copy_can_be_restored(backups, client, auth_headers, db, monkeypatch):
    _job(db, 0)
    _at(backups, monkeypatch)
    status = client.get("/api/backup/auto").json()
    assert status["count"] == 1 and status["latest"] and status["directory"] == str(backups.BACKUP_DIR)
    db.execute("DELETE FROM jobs")
    db.commit()
    db.close()
    copy = backups.list_backups()[0]
    res = client.post("/api/backup/restore", headers=auth_headers, files={"file": (copy.name, copy.read_bytes())})
    assert res.status_code == 200, res.text
    assert [job["name"] for job in client.get("/api/jobs").json()] == ["nightly"]


def test_jobs_cannot_reach_a_separate_backup_folder(app_ctx, client, auth_headers, monkeypatch, tmp_path):
    validation = importlib.import_module("backend.validation")
    monkeypatch.setattr(validation, "BACKUP_DIR", tmp_path / "copies" / "rynctl")
    for path in ("copies/", "copies/rynctl/", "copies/rynctl/x.db"):
        res = client.post("/api/jobs", headers=auth_headers,
                          json={"name": "n", "source": f"{tmp_path}/{path}", "destination": "/b"})
        assert res.status_code == 400, path
