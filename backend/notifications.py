"""
Alerts about jobs and backups: a JSON webhook, Slack, Discord, Telegram, and email.
Every configured channel gets each alert, and one that fails does not hold back the others.
"""

import json
import logging
import smtplib
import ssl
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from email.message import EmailMessage

from backend import config

logger = logging.getLogger(__name__)

TIMEOUT_SECS = 10
DISCORD_LIMIT = 2000
TELEGRAM_LIMIT = 4096


def _post(url: str, payload: dict) -> None:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        # Discord refuses Python's default user agent.
        headers={"Content-Type": "application/json", "User-Agent": "rynctl-monitor"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECS):
        pass


def _slack(title: str, body: str) -> None:
    text = f"{title}\n{body}".strip()
    # Unescaped, "<!channel>" in a file name would notify everyone.
    for char, escaped in (("&", "&amp;"), ("<", "&lt;"), (">", "&gt;")):
        text = text.replace(char, escaped)
    _post(config.SLACK_WEBHOOK_URL, {"text": text})


def _discord(title: str, body: str) -> None:
    text = f"{title}\n{body}".strip()[:DISCORD_LIMIT]
    _post(config.DISCORD_WEBHOOK_URL, {"content": text, "allowed_mentions": {"parse": []}})


def _telegram(title: str, body: str) -> None:
    _post(
        f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/sendMessage",
        {"chat_id": config.TELEGRAM_CHAT_ID, "text": f"{title}\n{body}".strip()[:TELEGRAM_LIMIT]},
    )


def _email(title: str, body: str) -> None:
    message = EmailMessage()
    message["Subject"] = f"[Rynctl] {' '.join(title.split())}"
    message["From"] = config.SMTP_FROM
    message["To"] = ", ".join(config.EMAIL_TO)
    message.set_content(body or title)

    context = ssl.create_default_context()
    if config.SMTP_SECURITY == "ssl":
        smtp = smtplib.SMTP_SSL(config.SMTP_HOST, config.SMTP_PORT, timeout=TIMEOUT_SECS, context=context)
    else:
        smtp = smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=TIMEOUT_SECS)
    with smtp:
        if config.SMTP_SECURITY == "starttls":
            smtp.starttls(context=context)
        if config.SMTP_USER:
            smtp.login(config.SMTP_USER, config.SMTP_PASSWORD)
        smtp.send_message(message)


def _chat_channels() -> dict:
    """The configured channels that get a readable message."""
    channels = {}
    if config.SLACK_WEBHOOK_URL:
        channels["Slack"] = _slack
    if config.DISCORD_WEBHOOK_URL:
        channels["Discord"] = _discord
    if config.TELEGRAM_BOT_TOKEN and config.TELEGRAM_CHAT_ID:
        channels["Telegram"] = _telegram
    if config.SMTP_HOST and config.SMTP_FROM and config.EMAIL_TO:
        channels["Email"] = _email
    return channels


def channel_names() -> list[str]:
    return (["Webhook"] if config.WEBHOOK_URL else []) + list(_chat_channels())


def _wanted(setting: str, event: str) -> bool:
    """Whether a channel set to "failure", "success" or "all" wants this event."""
    return setting == "all" or ("success" if event == "success" else "failure") in setting


def _describe_error(exc: Exception) -> str:
    """Explain a failure without the address, which holds a secret for most channels."""
    if isinstance(exc, urllib.error.HTTPError):
        return f"The service answered HTTP {exc.code}"
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return "The mail server refused the user name or password"
    if isinstance(exc, smtplib.SMTPResponseException):
        return f"The mail server answered {exc.smtp_code}"
    if isinstance(exc, urllib.error.URLError) and isinstance(exc.reason, Exception):
        exc = exc.reason
    return f"Could not connect or send ({type(exc).__name__})"


def _send(event: str, title: str, body: str, payload: dict, everywhere: bool = False) -> list[dict]:
    """Send to every channel that wants the event, at the same time. Returns each result."""
    sends = {}
    if config.WEBHOOK_URL and (everywhere or _wanted(config.WEBHOOK_EVENTS, event)):
        sends["Webhook"] = lambda: _post(config.WEBHOOK_URL, {"event": event, "message": title, **payload})
    if everywhere or _wanted(config.NOTIFY_EVENTS, event):
        for name, send in _chat_channels().items():
            sends[name] = lambda send=send: send(title, body)
    if not sends:
        return []

    def _attempt(item) -> dict:
        name, send = item
        try:
            send()
        except Exception as exc:
            error = _describe_error(exc)
            logger.error("%s alert not sent: %s", name, error)
            return {"channel": name, "ok": False, "error": error}
        logger.info("%s alert sent: %s", name, title)
        return {"channel": name, "ok": True, "error": ""}

    with ThreadPoolExecutor(max_workers=len(sends)) as pool:
        return list(pool.map(_attempt, sends.items()))


def _job_payload(job: dict) -> dict:
    return {key: job.get(key) for key in ("id", "name", "source", "destination")}


def _route(job: dict) -> str:
    host = f"{job['remote_host']}:" if job.get("remote_host") else ""
    return f"{job.get('source')} → {host}{job.get('destination')}"


def _size(count: int) -> str:
    size = float(count)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024:
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def notify_run(job: dict, run: dict, event: str = "failure") -> None:
    """Report a finished run. The event is "success" or "failure"."""
    if event == "success":
        title = f"✅ {job.get('name')} finished"
        detail = f"{run.get('files_transferred') or 0} files, {_size(run.get('bytes_transferred') or 0)}"
    else:
        title = f"❌ {job.get('name')} failed"
        detail = run.get("error_message") or "No details were recorded"
    keys = ("id", "status", "exit_code", "error_message", "started_at", "finished_at",
            "bytes_transferred", "files_transferred")
    _send(event, title, f"{_route(job)}\n{detail}",
          {"job": _job_payload(job), "run": {key: run.get(key) for key in keys}})


def notify_stale(job: dict, last_success: str | None) -> None:
    """Report a job that has gone too long without a successful run."""
    days = job["alert_after_days"]
    title = f"⚠️ {job['name']} has had no successful run for {days} day{'' if days == 1 else 's'}"
    detail = f"Last success: {last_success} UTC" if last_success else "It has never succeeded"
    _send("stale", title, f"{_route(job)}\n{detail}",
          {"job": _job_payload(job), "last_success": last_success})


def notify_backup_failed(error: str) -> None:
    _send("backup_failed", "❌ Automatic backup of the Rynctl database failed", error, {"error": error})


def send_test() -> list[dict]:
    """Send a test alert to every configured channel, whatever events it wants."""
    return _send("test", "🔔 Test alert from Rynctl Monitor", "Alerts on this channel work.", {}, everywhere=True)
