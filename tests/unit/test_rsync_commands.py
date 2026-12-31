"""Jobs run against the real rsync binary, plus the limits on what a job may do."""

import os
import pwd
from pathlib import Path

import pytest


def _run(db, rsync_module, **fields):
    columns = ", ".join(fields)
    cur = db.execute(
        f"INSERT INTO jobs (name, {columns}) VALUES ('job', {', '.join('?' * len(fields))})",
        tuple(str(v) for v in fields.values()),
    )
    db.commit()
    rsync_module.run_rsync_job(cur.lastrowid)
    return db.execute(
        "SELECT * FROM job_runs WHERE job_id = ? ORDER BY id DESC", (cur.lastrowid,)
    ).fetchone()


@pytest.mark.parametrize("flags", ["-a -v -h", "-avh", "-a --delete --partial", ""])
def test_separate_flags_copy_files(db, rsync_module, tmp_path, flags):
    source = tmp_path / "src"
    source.mkdir()
    (source / "a.txt").write_text("hello")

    run = _run(db, rsync_module, source=f"{source}/", destination=f"{tmp_path}/dst/", flags=flags)

    assert run["status"] == "success", run["error_message"]
    assert (tmp_path / "dst" / "a.txt").read_text() == "hello"


def _create(client, headers, **fields):
    body = {"name": "job", "source": "/tmp/src", "destination": "/tmp/dst", **fields}
    return client.post("/api/jobs", json=body, headers=headers)


@pytest.mark.parametrize("fields", [
    {"ssh_key": "/dev/null -o ProxyCommand=id"},
    {"ssh_key": "/dev/null\t-oProxyCommand=id"},
    {"ssh_key": "'/dev/null'"},
    {"remote_host": "user@-oProxyCommand=id"},
    {"remote_host": "host -oProxyCommand=id"},
    {"source": "user@-oProxyCommand=id:/x"},
    {"custom_flags": "user@-oProxyCommand=id:/x"},
    {"custom_flags": "--daemon"},
    {"custom_flags": "--old-args"},
    {"custom_flags": "--"},
    {"custom_flags": "-aM--rsync-path=id"},
    {"custom_flags": "--remote-option=--config=/tmp/x"},
    {"remote_host": "/tmp/x"},
    {"source": ":/tmp/x"},
])
def test_ssh_option_injection_is_rejected(client, auth_headers, fields):
    assert _create(client, auth_headers, **fields).status_code == 400


def test_saved_job_with_injected_ssh_option_does_not_run(db, rsync_module, tmp_path):
    marker = tmp_path / "ran"
    run = _run(
        db, rsync_module, source="/tmp/src", destination="/tmp/dst", remote_host="h",
        ssh_key=f'/dev/null -o ProxyCommand="touch {marker}"',
    )
    assert run["status"] == "failed"
    assert "ssh_key" in run["error_message"]
    assert not marker.exists()


@pytest.mark.parametrize("fields", [
    {"source": "{data}/rynctl.db"},
    {"source": "{data}/../data/"},
    {"source": "/"},
    {"destination": "{data}/"},
    {"flags": "-a {data}/rynctl.db"},
    {"custom_flags": "{data}/rynctl.db"},
    {"custom_flags": "--log-file={data}/rynctl.db"},
    {"custom_flags": "--log-file {data}/rynctl.db"},
    {"custom_flags": "-T {data}"},
    {"custom_flags": "--filter='merge {data}/rynctl.db'"},
    {"custom_flags": "-f '. {data}/rynctl.db'"},
    {"custom_flags": "-vf 'merge {data}/rynctl.db'"},
    {"custom_flags": "-aT {data}"},
    {"custom_flags": "--remote-option=--log-file={data}/x"},
    {"custom_flags": "--remote-option --log-file={data}/x"},
    {"custom_flags": "-aM--log-file={data}/x"},
    {"custom_flags": "--partial-dir=../data/x", "destination": "{data}/../dst"},
])
def test_jobs_cannot_touch_app_data(app_ctx, client, auth_headers, fields):
    data = app_ctx["data_dir"]
    res = _create(client, auth_headers, **{k: v.format(data=data) for k, v in fields.items()})
    assert res.status_code == 400
    assert "data directory" in res.json()["detail"]


@pytest.mark.parametrize("fields", [
    {"custom_flags": "--from0 --files-from=/proc/self/environ"},
    {"custom_flags": "--exclude-from /proc/1/environ"},
    {"source": "/proc/self/environ"},
    {"source": "{ssh}/"},
    {"destination": "{ssh}/"},
    {"destination": "{ssh}/.."},
    {"custom_flags": "--log-file={ssh}/config"},
    {"custom_flags": "--files-from={app}/.env"},
    {"destination": "{app}/backend/"},
])
def test_jobs_cannot_use_secrets_or_code_of_the_app(client, auth_headers, fields):
    paths = {
        "ssh": Path(pwd.getpwuid(os.getuid()).pw_dir) / ".ssh",
        "app": Path(__file__).resolve().parents[2],
    }
    res = _create(client, auth_headers, **{k: v.format(**paths) for k, v in fields.items()})
    assert res.status_code == 400
    assert "Jobs cannot use" in res.json()["detail"]


def test_programs_started_by_the_app_do_not_get_its_secrets(monkeypatch, app_ctx):
    from backend.config import child_env
    monkeypatch.setenv("SSH_AUTH_SOCK", "/tmp/agent")
    assert child_env()["SSH_AUTH_SOCK"] == "/tmp/agent"
    assert not [key for key in child_env() if key.startswith("RYNCTL_")]


def test_symlink_to_app_data_is_rejected_when_the_job_runs(app_ctx, db, rsync_module, tmp_path):
    link = tmp_path / "link"
    link.symlink_to(app_ctx["data_dir"])
    run = _run(db, rsync_module, source=f"{link}/", destination=f"{tmp_path}/out/")
    assert run["status"] == "failed"
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("fields", [
    {"custom_flags": "--exclude=/ --exclude /cache --filter='- /tmp'"},
    {"custom_flags": "--timeout=300 --partial-dir=.rsync-partial"},
    {"custom_flags": "--link-dest=/backups/latest"},
    {"custom_flags": "--timeout 300 --chmod u+w --out-format '%n' --max-size 1G -B 4096"},
    {"custom_flags": "-M--fake-super --remote-option=--sparse", "remote_host": "host"},
    {"custom_flags": "--partial-dir=.rsync-partial", "destination": "host:/dst"},
    {"custom_flags": "--partial-dir=.rsync-partial", "destination": "/data", "remote_host": "host"},
    {"source": "user@host:/", "destination": "/tmp/dst"},
    {"remote_host": "user@host", "ssh_key": "~/.ssh/id_rsa", "destination": "/data"},
    {"source": "rsync://host/module"},
])
def test_ordinary_settings_are_accepted(client, auth_headers, fields):
    res = _create(client, auth_headers, **fields)
    assert res.status_code == 200, res.text


@pytest.mark.parametrize("flags", ["-a", "-avh", "-a -h -h"])
def test_large_sizes_are_recorded(db, rsync_module, tmp_path, flags):
    source = tmp_path / "src"
    source.mkdir()
    with open(source / "big", "wb") as f:
        f.truncate(3_000_000)

    run = _run(db, rsync_module, source=f"{source}/", destination=f"{tmp_path}/dst/", flags=flags)

    # -h rounds what rsync prints, so only a small error is allowed.
    assert run["bytes_transferred"] == pytest.approx(3_000_000, rel=0.05)
    assert run["total_size"] == pytest.approx(3_000_000, rel=0.05)


@pytest.mark.parametrize("printed, expected", [
    ("0", 0), ("999", 999), ("1,234", 1234), ("2147483648", 2147483648),
    ("1.50K", 1_500), ("2.15G", 2_150_000_000), ("1.20T", 1_200_000_000_000), ("3.00P", 3_000_000_000_000_000),
])
def test_sizes_are_read_in_every_format_rsync_prints(rsync_module, printed, expected):
    stats = rsync_module.parse_rsync_stats(
        f"Number of regular files transferred: 1,002\n"
        f"Total file size: {printed} bytes\nTotal transferred file size: {printed} bytes\n"
    )
    assert stats == {"bytes_transferred": expected, "total_size": expected, "files_transferred": 1002}
