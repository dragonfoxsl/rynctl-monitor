"""Health, metrics, import, backup, and paging behaviour an operator relies on."""

import socket
import sqlite3
import threading
import time

import pytest

JOB = {"source": "/tmp/src", "destination": "/tmp/dst"}


def test_health_returns_503_when_degraded(client, app_ctx, monkeypatch):
    assert client.get("/api/health").status_code == 200
    from backend.routes import health
    monkeypatch.setattr(health, "workers_alive", lambda: False)
    res = client.get("/api/health")
    assert res.status_code == 503
    assert res.json() == {"status": "degraded", "checks": {"db": True, "scheduler": True, "workers": False}}


def test_slow_ssh_server_does_not_block_other_requests(client, auth_headers):
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        body = {"host": "x@127.0.0.1", "port": str(server.getsockname()[1])}
        test = threading.Thread(target=lambda: client.post("/api/ssh/test", json=body, headers=auth_headers))
        test.start()
        held, _ = server.accept()
        started = time.monotonic()
        assert client.get("/api/health").status_code == 200
        assert time.monotonic() - started < 2
        assert test.is_alive()
        held.close()
    test.join()


def test_metrics_need_a_session_or_the_token(client, monkeypatch):
    from backend.routes import metrics_route
    bearer = {"Authorization": "Bearer scrape-token"}
    assert client.get("/api/metrics").status_code == 401
    assert client.get("/api/metrics", headers={"Authorization": "Bearer "}).status_code == 401
    assert client.get("/api/metrics", headers=bearer).status_code == 401
    monkeypatch.setattr(metrics_route, "METRICS_TOKEN", "scrape-token")
    assert client.get("/api/metrics", headers=bearer).status_code == 200
    assert client.get("/metrics", headers={"Authorization": "Bearer wrong"}).status_code == 401


def test_api_schema_is_not_served_and_unknown_api_paths_are_404(client):
    assert client.get("/api/nope").status_code == 404
    assert "openapi" not in client.get("/openapi.json").text


def test_refused_import_saves_and_schedules_nothing(client, auth_headers, app_ctx):
    from backend.scheduler import scheduler
    good = {**JOB, "name": "good", "schedule_cron": "* * * * *", "schedule_enabled": 1}
    bad = {**JOB, "name": "bad", "schedule_cron": "nope"}
    res = client.post("/api/jobs/import", json={"jobs": [good, bad]}, headers=auth_headers)
    assert res.status_code == 400
    assert "'bad'" in res.json()["detail"]
    assert client.get("/api/jobs").json() == []
    assert not [j for j in scheduler.get_jobs() if j.id.startswith("rsync_job_")]

    assert client.post("/api/jobs/import", json={"jobs": [good]}, headers=auth_headers).json()["created"] == 1
    assert client.get("/api/jobs").json()[0]["next_run"]


def test_schedule_without_times_is_refused(client, auth_headers):
    body = {**JOB, "name": "j", "schedule_enabled": 1}
    assert client.post("/api/jobs", json=body, headers=auth_headers).status_code == 400
    job = client.post("/api/jobs", json={**JOB, "name": "j"}, headers=auth_headers).json()
    url = f"/api/jobs/{job['id']}"
    assert client.put(url, json={"schedule_enabled": 1}, headers=auth_headers).status_code == 400
    assert client.put(url, json={"schedule_enabled": 1, "schedule_cron": "0 3 * * *"}, headers=auth_headers).status_code == 200
    assert client.put(url, json={"schedule_cron": ""}, headers=auth_headers).status_code == 400


@pytest.mark.parametrize("entry", ["0 1 * * * rsync 'a b c", "", "0 1 * * * tar x y"])
def test_unreadable_crontab_entry_is_a_client_error(client, auth_headers, entry):
    assert client.post("/api/crontab/import", json={"entry": entry}, headers=auth_headers).status_code == 400


def test_backup_and_restore_are_audited_private_and_leave_no_stuck_run(client, auth_headers, db, app_ctx):
    job_id = db.execute("INSERT INTO jobs (name, source, destination) VALUES ('j', '/a', '/b')").lastrowid
    db.execute("INSERT INTO job_runs (job_id, status) VALUES (?, 'running')", (job_id,))
    db.commit()
    snapshot = client.get("/api/backup/download", headers=auth_headers).content
    assert client.get("/api/audit").json()[0]["action"] == "backup_download"
    db.close()

    res = client.post("/api/backup/restore", files={"file": ("mine.db", snapshot)}, headers=auth_headers)
    assert res.status_code == 200
    latest = client.get("/api/audit").json()[0]
    assert (latest["action"], latest["details"]) == ("backup_restore", "Restored 'mine.db'")
    assert client.get(f"/api/jobs/{job_id}/runs").json()[0]["status"] == "failed"

    files = list(app_ctx["data_dir"].glob("rynctl*.db*"))
    assert len(files) >= 2
    assert {f.stat().st_mode & 0o777 for f in files} == {0o600}


def test_runs_can_be_paged_and_filtered(client, auth_headers, db):
    for name in ("alpha", "100%"):
        job_id = db.execute("INSERT INTO jobs (name, source, destination) VALUES (?, '/a', '/b')", (name,)).lastrowid
        for n in range(30):
            db.execute("INSERT INTO job_runs (job_id, status) VALUES (?, ?)", (job_id, "failed" if n % 3 else "success"))
    db.commit()

    def get(query):
        return client.get(f"/api/runs?{query}").json()
    page = get("limit=25&offset=50")
    assert (page["total"], len(page["runs"])) == (60, 10)
    assert get("status=success")["total"] == 20
    assert get("q=ALPHA")["total"] == 30
    assert get("q=%25")["total"] == 30
    assert {r["job_id"] for r in get(f"job_id={job_id}")["runs"]} == {job_id}
    assert client.get("/api/runs?limit=1000").status_code == 422


def test_daily_stats_cover_seven_local_days(client, auth_headers, db):
    db.execute("INSERT INTO jobs (name, source, destination) VALUES ('j', '/a', '/b')")
    db.execute("INSERT INTO job_runs (job_id, status) VALUES (1, 'success')")
    db.commit()
    daily = client.get("/api/stats").json()["daily"]
    with sqlite3.connect(":memory:") as conn:
        today, first = conn.execute("SELECT date('now', 'localtime'), date('now', 'localtime', '-6 days')").fetchone()
    assert [daily[0]["day"], daily[-1]["day"], len(daily)] == [first, today, 7]
    assert [d["runs"] for d in daily] == [0] * 6 + [1]


@pytest.mark.parametrize("line", [
    "0 3 * * * /usr/bin/rsync -a --exclude 'my files' /a/ /b/ >> /var/log/x.log 2>&1",
    "0 3 * * * rsync -a --exclude 'my files' /a/ /b/ 2>/dev/null",
])
def test_crontab_import_leaves_out_output_redirection(client, auth_headers, line):
    job_id = client.post("/api/crontab/import", json={"entry": line}, headers=auth_headers).json()["job_id"]
    job = client.get(f"/api/jobs/{job_id}").json()
    assert (job["source"], job["destination"]) == ("/a/", "/b/")
    assert job["custom_flags"] == "--exclude 'my files'"


@pytest.mark.parametrize("line", [
    "0 3 * * * cd /srv && rsync -a a/ /b/",
    "0 3 * * * rsync -a /a/ /b/ | logger",
    "0 3 * * * rsync -a /a/ /b/$(date +%F)",
])
def test_crontab_import_refuses_lines_that_need_a_shell(client, auth_headers, line):
    assert client.post("/api/crontab/import", json={"entry": line}, headers=auth_headers).status_code == 400
    assert client.get("/api/jobs").json() == []


@pytest.mark.parametrize("login", [
    {"host": "-oProxyCommand=touch /tmp/x"},
    {"host": "user@-oProxyCommand=x"},
    {"host": "server extra"},
    {"host": "server", "key": "-oProxyCommand=x"},
    {"host": "server", "port": "22 -oProxyCommand=x"},
])
def test_ssh_test_and_browse_refuse_values_that_could_add_ssh_options(client, auth_headers, monkeypatch, login):
    monkeypatch.setattr("backend.routes.transfer.subprocess.run", lambda *a, **k: pytest.fail("ssh was started"))
    assert client.post("/api/ssh/test", json=login, headers=auth_headers).status_code == 400
    assert client.post("/api/browse", json={**login, "path": "/"}, headers=auth_headers).status_code == 400


def test_large_requests_are_refused_before_they_are_read(client, app_ctx, db):
    big = b"x" * 70_000
    form = {"files": {"file": ("a.db", big)}}
    assert client.post("/api/backup/restore", **form).status_code == 413
    # Without a length up front, as a chunked upload
    chunked = client.post("/api/auth/login", content=iter([big]), headers={"Content-Type": "application/json"})
    assert chunked.status_code == 413
    # A signed-in user may send more than a visitor, and only an admin a whole database
    token = app_ctx["security"].create_session(1)
    bearer = {"Authorization": f"Bearer {token}"}
    assert client.post("/api/backup/restore", headers=bearer, **form).status_code == 400
    db.execute("UPDATE users SET role = 'rsync' WHERE id = 1")
    db.commit()
    huge = {"files": {"file": ("a.db", b"x" * (11 * 1024 * 1024))}}
    assert client.post("/api/backup/restore", headers=bearer, **huge).status_code == 413


def test_restore_does_not_revive_ended_sessions(client, auth_headers, app_ctx, db):
    ended = {"Authorization": f"Bearer {app_ctx['security'].create_session(1)}"}
    assert client.get("/api/auth/me", headers=ended).status_code == 200
    snapshot = client.get("/api/backup/download").content
    cookie = client.cookies["session_token"]
    client.cookies.clear()
    assert client.post("/api/auth/logout", headers=ended).status_code == 200
    db.close()
    client.cookies["session_token"] = cookie
    files = {"file": ("mine.db", snapshot)}
    assert client.post("/api/backup/restore", files=files, headers=auth_headers).status_code == 200
    assert client.get("/api/auth/me").status_code == 200  # the admin who restored stays signed in
    client.cookies.clear()
    assert client.get("/api/auth/me", headers=ended).status_code == 401


def test_log_paths_from_the_database_cannot_leave_the_log_folder(client, auth_headers, app_ctx, db, tmp_path):
    outside = tmp_path / "outside.log"
    outside.write_text("private")
    db.execute("INSERT INTO jobs (name, source, destination) VALUES ('j', '/a', '/b')")
    db.execute("INSERT INTO job_runs (job_id, status, finished_at, log_file) VALUES (1, 'failed', '2020-01-01 00:00:00', ?)",
               (str(outside),))
    db.commit()
    assert client.get("/api/runs/1/log").json()["content"] == ""
    assert app_ctx["database"].prune_old_runs(1) == 1
    assert outside.exists()


def test_crontab_is_hidden_from_readonly_users(client, auth_headers, db):
    assert client.get("/api/crontab").status_code == 200
    db.execute("UPDATE users SET role = 'readonly' WHERE id = 1")
    db.commit()
    assert client.get("/api/crontab").status_code == 403


def test_api_answers_are_not_cached(client):
    assert client.get("/api/health").headers["cache-control"] == "no-store"


def test_failed_sign_in_is_logged(client, caplog):
    client.post("/api/auth/login", json={"username": "admin\nfake line", "password": "x"})
    assert "Failed sign-in for 'admin\\nfake line'" in caplog.text
