"""Jobs, the connection test, and remote browse against a real SSH server."""

import getpass
import os
import shutil
import signal
import socket
import subprocess
import threading
import time
from pathlib import Path

import pytest

SSHD = shutil.which("sshd") or "/usr/sbin/sshd"


def _keygen(path):
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(path)], check=True)


class Server:
    def __init__(self, root):
        self.root = root
        self.key = root / "id"
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = str(sock.getsockname()[1])
        _keygen(self.key)
        self.proc = None

    def start(self):
        host_key = self.root / f"host{time.monotonic_ns()}"
        _keygen(host_key)
        if os.geteuid() == 0:
            os.makedirs("/run/sshd", exist_ok=True)
        options = {
            "ListenAddress": "127.0.0.1", "AuthorizedKeysFile": self.root / "id.pub",
            "StrictModes": "no", "PidFile": "none", "PermitRootLogin": "yes",
            "PasswordAuthentication": "no", "KbdInteractiveAuthentication": "no",
        }
        args = [arg for name, value in options.items() for arg in ("-o", f"{name}={value}")]
        self.proc = subprocess.Popen(
            [SSHD, "-D", "-f", "/dev/null", "-h", str(host_key), "-p", self.port, *args]
        )
        for _ in range(100):
            with socket.socket() as sock:
                if sock.connect_ex(("127.0.0.1", int(self.port))) == 0:
                    return
            time.sleep(0.05)
        raise RuntimeError("sshd did not start")

    def signal_all(self, sig):
        """Signal sshd and its sessions; stopping them looks like a frozen server."""
        pids = [self.proc.pid]
        for pid in pids:
            try:
                pids += map(int, Path(f"/proc/{pid}/task/{pid}/children").read_text().split())
                os.kill(pid, sig)
            except (FileNotFoundError, ProcessLookupError):
                pass  # A session that has just ended

    def stop(self):
        self.proc.terminate()
        self.proc.wait()


@pytest.fixture
def server(tmp_path):
    if not os.path.exists(SSHD):
        pytest.skip("needs openssh-server")
    root = tmp_path / "ssh"
    root.mkdir()
    server = Server(root)
    server.start()
    yield server
    server.stop()


@pytest.fixture
def host():
    return f"{getpass.getuser()}@127.0.0.1"


@pytest.fixture
def run_job(client, auth_headers, rsync_module, server):
    def _run(**fields):
        body = {"name": "ssh", "ssh_port": server.port, "ssh_key": str(server.key), **fields}
        res = client.post("/api/jobs", json=body, headers=auth_headers)
        assert res.status_code == 200, res.text
        job_id = res.json()["id"]
        rsync_module.run_rsync_job(job_id)
        return client.get(f"/api/jobs/{job_id}/runs").json()[0]
    return _run


def test_push_and_pull_with_a_new_host(app_ctx, run_job, tmp_path, host):
    source, remote, back = tmp_path / "src", tmp_path / "remote", tmp_path / "back"
    source.mkdir()
    (source / "a.txt").write_text("hello")

    push = run_job(source=f"{source}/", destination=f"{remote}/", remote_host=host, flags="-a -z")
    assert push["status"] == "success", push["error_message"]
    assert push["files_transferred"] == 1
    pull = run_job(source=f"{host}:{remote}/", destination=f"{back}/")
    assert pull["status"] == "success", pull["error_message"]
    assert (back / "a.txt").read_text() == "hello"
    # Kept where Docker can write it, so the next run can detect a changed key.
    assert (app_ctx["data_dir"] / "known_hosts").read_text()


def test_changed_host_key_is_refused(run_job, server, tmp_path, host):
    (tmp_path / "f").write_text("x")
    fields = {"source": str(tmp_path / "f"), "destination": f"{tmp_path}/out/", "remote_host": host}
    first = run_job(**fields)
    assert first["status"] == "success", first["error_message"]

    server.stop()
    server.start()
    run = run_job(**fields)
    assert run["status"] == "failed"
    assert "Host key verification failed" in run["error_message"]


@pytest.mark.parametrize("freeze", ["before connecting", "during the transfer"])
def test_a_frozen_server_fails_the_run(run_job, rsync_module, server, tmp_path, host, monkeypatch, freeze):
    monkeypatch.setattr("backend.ssh.CONNECT_TIMEOUT_SECS", 1, raising=False)
    monkeypatch.setattr("backend.ssh.KEEPALIVE_SECS", 1, raising=False)
    source, out = tmp_path / "src", tmp_path / "out"
    source.mkdir()
    (source / "big").write_bytes(os.urandom(3_000_000))
    runs = []
    job = threading.Thread(target=lambda: runs.append(run_job(
        source=f"{source}/", destination=f"{out}/", remote_host=host, bandwidth_limit="100")))
    try:
        if freeze == "before connecting":
            server.signal_all(signal.SIGSTOP)
        job.start()
        if freeze == "during the transfer":
            deadline = time.monotonic() + 10
            while not list(out.glob(".big.*")) and time.monotonic() < deadline:
                time.sleep(0.05)
            assert list(out.glob(".big.*")), "the transfer did not start"
            server.signal_all(signal.SIGSTOP)
        job.join(30)
        hung = job.is_alive()
    finally:
        rsync_module.terminate_active_runs()
        server.signal_all(signal.SIGCONT)
        job.join(15)
    assert not hung, "the run was still going 30 seconds after the server froze"
    assert runs[0]["status"] == "failed"
    assert "timed out" in runs[0]["error_message"] or "not responding" in runs[0]["error_message"]


def test_connection_test_and_browse(client, auth_headers, server, tmp_path, host):
    (tmp_path / "folder").mkdir()
    login = {"host": host, "port": server.port, "key": str(server.key)}
    tested = client.post("/api/ssh/test", json=login, headers=auth_headers).json()
    assert tested["ok"], tested["message"]
    listed = client.post("/api/browse", json={**login, "path": str(tmp_path)}, headers=auth_headers)
    assert "folder" in [entry["name"] for entry in listed.json()["entries"]]


@pytest.mark.parametrize("source, uses_ssh", [
    ("host:/x", True), ("user@host:x", True), ("/local/a:b", False),
    ("host::module", False), ("rsync://host/module", False), ("/local", False),
])
def test_ssh_is_only_set_up_for_ssh_locations(rsync_module, source, uses_ssh):
    cmd = rsync_module.build_rsync_command({"source": source, "destination": "/tmp/dst"})
    assert ("-e" in cmd) is uses_ssh
