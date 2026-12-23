"""Alert channels: what each one sends, which events it wants, and what stays secret."""

import email
import importlib
import json
import socketserver
import threading
import urllib.error
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

JOB = {"id": 1, "name": "nightly", "source": "/a", "destination": "/b", "remote_host": "me@host"}
FAILED = {"id": 7, "status": "failed", "exit_code": 23, "error_message": "rsync: <!channel> & denied"}
SECRET_URL = "https://hooks.example.com/services/top-secret"


@pytest.fixture
def notifications(app_ctx):
    return importlib.import_module("backend.notifications")


@pytest.fixture
def setup(notifications, monkeypatch):
    def _set(**values):
        for key, value in values.items():
            monkeypatch.setattr(notifications.config, key, value)
    return _set


@pytest.fixture
def posts(notifications, monkeypatch):
    sent = []
    monkeypatch.setattr(notifications, "_post", lambda url, payload: sent.append((url, payload)))
    return sent


def test_each_chat_channel_gets_its_own_format(notifications, setup, posts):
    setup(SLACK_WEBHOOK_URL="slack", DISCORD_WEBHOOK_URL="discord", TELEGRAM_BOT_TOKEN="T", TELEGRAM_CHAT_ID="42")
    notifications.notify_run(JOB, FAILED | {"error_message": "<!channel> " + "x" * 5000}, "failure")
    sent = dict(posts)
    assert sent["slack"]["text"].startswith("❌ nightly failed\n/a → me@host:/b\n&lt;!channel&gt;")
    assert len(sent["discord"]["content"]) == 2000
    assert sent["discord"]["allowed_mentions"] == {"parse": []}
    telegram = sent["https://api.telegram.org/botT/sendMessage"]
    assert telegram["chat_id"] == "42" and len(telegram["text"]) == 4096


@pytest.mark.parametrize("setting, expected", [
    ("failure", ["failure", "stale"]), ("success", ["success"]), ("all", ["success", "failure", "stale"]),
])
def test_channels_only_get_the_events_they_want(notifications, setup, posts, setting, expected):
    setup(WEBHOOK_URL="hook", WEBHOOK_EVENTS=setting)
    notifications.notify_run(JOB, FAILED | {"status": "success"}, "success")
    notifications.notify_run(JOB, FAILED, "failure")
    notifications.notify_stale(JOB | {"alert_after_days": 2}, None)
    assert [payload["event"] for _, payload in posts] == expected


def test_webhook_keeps_its_job_and_run_fields(notifications, setup, posts):
    setup(WEBHOOK_URL="hook")
    notifications.notify_run(JOB, FAILED, "failure")
    payload = posts[0][1]
    assert payload["job"] == {"id": 1, "name": "nightly", "source": "/a", "destination": "/b"}
    assert payload["run"]["exit_code"] == 23 and payload["run"]["error_message"] == FAILED["error_message"]


def test_a_broken_channel_does_not_stop_the_others_or_leak_its_address(notifications, setup, monkeypatch, caplog):
    def _post(url, payload):
        if url == SECRET_URL:
            raise urllib.error.HTTPError(url, 404, SECRET_URL, None, None)

    monkeypatch.setattr(notifications, "_post", _post)
    setup(SLACK_WEBHOOK_URL=SECRET_URL, DISCORD_WEBHOOK_URL="discord")
    results = {r["channel"]: r for r in notifications.send_test()}
    assert results["Discord"]["ok"] and results["Slack"]["error"] == "The service answered HTTP 404"
    setup(SLACK_WEBHOOK_URL="top-secret-without-a-scheme")
    monkeypatch.undo()
    assert "secret" not in caplog.text


def test_malformed_address_is_not_shown(notifications, setup):
    setup(SLACK_WEBHOOK_URL="top-secret-without-a-scheme")
    assert "secret" not in notifications.send_test()[0]["error"]


def test_posts_json_with_a_user_agent_discord_accepts(notifications, setup):
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            seen.append((self.headers["User-Agent"], json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            self.send_response(204)
            self.end_headers()

        def log_message(self, *args):
            pass

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        threading.Thread(target=server.handle_request, daemon=True).start()
        setup(DISCORD_WEBHOOK_URL=f"http://127.0.0.1:{server.server_port}/")
        assert notifications.send_test()[0]["ok"]
    assert seen[0][0] == "rynctl-monitor" and "Test alert" in seen[0][1]["content"]


def test_email_is_delivered_with_a_one_line_subject(notifications, setup):
    received = []

    class Smtp(socketserver.StreamRequestHandler):
        def handle(self):
            self.wfile.write(b"220 ready\r\n")
            while line := self.rfile.readline():
                if line.upper().startswith(b"DATA"):
                    self.wfile.write(b"354 go\r\n")
                    body = b""
                    while (line := self.rfile.readline()) != b".\r\n":
                        body += line
                    received.append(email.message_from_bytes(body, policy=email.policy.default))
                self.wfile.write(b"250 ok\r\n")

    with socketserver.TCPServer(("127.0.0.1", 0), Smtp) as server:
        threading.Thread(target=server.handle_request, daemon=True).start()
        setup(SMTP_HOST="127.0.0.1", SMTP_PORT=server.server_address[1], SMTP_SECURITY="none",
              SMTP_FROM="rynctl@example.com", EMAIL_TO=["a@example.com", "b@example.com"])
        notifications.notify_run(JOB | {"name": "two\nlines"}, FAILED, "failure")
    message = received[0]
    assert message["Subject"] == "[Rynctl] ❌ two lines failed"
    assert message["To"] == "a@example.com, b@example.com"
    assert "/a → me@host:/b" in message.get_content()


def test_only_admins_see_or_test_channels(client, auth_headers, setup, posts):
    assert client.post("/api/notifications/test", headers=auth_headers).status_code == 400
    setup(SLACK_WEBHOOK_URL=SECRET_URL)
    listed = client.get("/api/notifications")
    assert listed.json() == [{"channel": "Slack", "events": "failure"}] and "secret" not in listed.text
    assert client.post("/api/notifications/test", headers=auth_headers).json()[0]["ok"]

    client.post("/api/users", headers=auth_headers,
                json={"username": "operator", "password": "OperatorPass123", "role": "rsync"})
    client.post("/api/auth/login", json={"username": "operator", "password": "OperatorPass123"})
    assert client.get("/api/notifications").status_code == 403
