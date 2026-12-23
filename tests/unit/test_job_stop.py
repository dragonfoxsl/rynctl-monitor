"""Stopping jobs, using real processes and the real worker threads."""

import subprocess
import time

import pytest

SLEEP = ["sh", "-c", "sleep 30 & wait"]


def _wait(check, timeout=8):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if result := check():
            return result
        time.sleep(0.05)
    raise AssertionError("timed out")


@pytest.fixture
def make_job(client, auth_headers):
    def _make(**fields):
        body = {"name": "job", "source": "/tmp/src", "destination": "/tmp/dst", **fields}
        return client.post("/api/jobs", json=body, headers=auth_headers).json()["id"]
    return _make


@pytest.fixture
def api(client, auth_headers):
    class Api:
        def post(self, job_id, action):
            return client.post(f"/api/jobs/{job_id}/{action}", headers=auth_headers)

        def runs(self, job_id):
            return client.get(f"/api/jobs/{job_id}/runs").json()

        def active(self, job_id):
            return next(j["active"] for j in client.get("/api/jobs").json() if j["id"] == job_id)
    return Api()


def test_stop_ends_the_whole_process_group_without_retrying(make_job, api, rsync_module, monkeypatch):
    monkeypatch.setattr(rsync_module, "build_rsync_command", lambda _job, _dry_run: SLEEP)
    job_id = make_job(retry_max=3, retry_delay=0)
    api.post(job_id, "run")
    proc = _wait(lambda: rsync_module._active.get(job_id))
    assert api.active(job_id)

    assert api.post(job_id, "stop").json()["state"] == "stopping"
    _wait(lambda: not api.active(job_id))

    [run] = api.runs(job_id)
    assert (run["status"], run["exit_code"]) == ("failed", rsync_module.STOPPED_RUN_EXIT_CODE)
    assert run["error_message"] == "Stopped by user"
    states = subprocess.run(["ps", "-eo", "pgid=,stat="], capture_output=True, text=True).stdout
    left = [line for line in states.splitlines() if line.split()[0] == str(proc.pid)]
    assert all(line.split()[1].startswith("Z") for line in left)
    assert api.post(job_id, "stop").status_code == 409


def test_stop_forces_a_process_that_ignores_sigterm(make_job, api, rsync_module, monkeypatch):
    monkeypatch.setattr(rsync_module, "STOP_GRACE_SECS", 0.3)
    stubborn = ["python3", "-c", "import signal,time; signal.signal(15, signal.SIG_IGN); time.sleep(30)"]
    monkeypatch.setattr(rsync_module, "build_rsync_command", lambda _job, _dry_run: stubborn)
    job_id = make_job()
    api.post(job_id, "run")
    _wait(lambda: rsync_module._active.get(job_id))
    time.sleep(0.5)

    api.post(job_id, "stop")
    _wait(lambda: not api.active(job_id))
    assert api.runs(job_id)[0]["exit_code"] == rsync_module.STOPPED_RUN_EXIT_CODE


def test_stuck_job_does_not_block_others_and_queued_job_can_be_cancelled(
    make_job, api, rsync_module, monkeypatch
):
    commands = {}
    monkeypatch.setattr(rsync_module, "build_rsync_command", lambda job, dry_run: commands[job["id"]])
    stuck, quick, stuck_too, queued = (make_job() for _ in range(4))
    commands.update({stuck: SLEEP, quick: ["true"], stuck_too: SLEEP, queued: ["true"]})

    api.post(stuck, "run")
    _wait(lambda: api.runs(stuck))
    api.post(quick, "run")
    _wait(lambda: [r for r in api.runs(quick) if r["status"] == "success"])

    api.post(stuck_too, "run")
    _wait(lambda: api.runs(stuck_too))
    api.post(queued, "run")
    assert api.post(queued, "stop").json()["state"] == "cancelled"
    assert not api.active(queued)

    api.post(stuck, "stop")
    api.post(stuck_too, "stop")
    _wait(lambda: not api.active(stuck) and not api.active(stuck_too))
    assert api.runs(queued) == []


def test_stop_cancels_a_pending_retry(make_job, api, rsync_module, monkeypatch):
    monkeypatch.setattr(rsync_module, "build_rsync_command", lambda _job, _dry_run: ["false"])
    job_id = make_job(retry_max=3, retry_delay=1)
    api.post(job_id, "run")
    _wait(lambda: [r for r in api.runs(job_id) if r["status"] == "failed"])
    time.sleep(0.2)

    assert api.post(job_id, "stop").json()["state"] == "cancelled"
    time.sleep(1.3)
    assert len(api.runs(job_id)) == 1


def test_readonly_user_cannot_stop_jobs(make_job, client, auth_headers):
    job_id = make_job()
    client.post(
        "/api/users",
        json={"username": "viewer", "password": "Viewer123", "role": "readonly"},
        headers=auth_headers,
    )
    client.post("/api/auth/login", json={"username": "viewer", "password": "Viewer123"})
    csrf = client.get("/api/auth/csrf").json()["csrf_token"]
    res = client.post(f"/api/jobs/{job_id}/stop", headers={"X-CSRF-Token": csrf})
    assert res.status_code == 403
