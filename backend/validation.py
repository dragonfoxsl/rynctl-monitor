"""
Validation helpers for cron expressions and local path browsing.
"""

import re
import shlex
from pathlib import Path

from fastapi import HTTPException
from apscheduler.triggers.cron import CronTrigger

from backend.config import BROWSE_ROOTS
from backend.database import BACKUP_DIR, DATA_DIR


_CRON_DAYS = ("sun", "mon", "tue", "wed", "thu", "fri", "sat")


def _cron_day_number(value: str) -> int:
    if value in _CRON_DAYS:
        return _CRON_DAYS.index(value)
    if value.isdigit() and int(value) <= 7:
        return int(value)
    raise ValueError(f"Unrecognized weekday '{value}'")


def _cron_weekdays(field: str) -> str:
    """Translate a cron weekday field to APScheduler day names.

    Cron counts from Sunday (0 or 7) but APScheduler counts from Monday (0), so
    numbers must never reach the trigger unchanged.
    """
    days = set()
    for part in field.lower().split(","):
        span, has_step, step = part.partition("/")
        if has_step and (not step.isdigit() or int(step) < 1):
            raise ValueError(f"Invalid weekday step '{part}'")
        if span == "*":
            if not has_step:
                return "*"
            first, last = 0, 6
        else:
            start, is_range, end = span.partition("-")
            first = _cron_day_number(start)
            last = _cron_day_number(end) if is_range else (6 if has_step else first)
            if is_range and end == "sun":
                last = 7
            if last < first:
                raise ValueError(f"Invalid weekday range '{span}'")
        days.update(day % 7 for day in range(first, last + 1, int(step or 1)))
    return ",".join(_CRON_DAYS[day] for day in sorted(days))


def build_cron_trigger(expr: str) -> CronTrigger:
    """Build a trigger from a standard five-field cron expression."""
    parts = expr.split()
    if len(parts) != 5:
        raise ValueError(f"Wrong number of fields; got {len(parts)}, expected 5")
    minute, hour, day, month, weekday = parts
    return CronTrigger(
        minute=minute, hour=hour, day=day, month=month, day_of_week=_cron_weekdays(weekday)
    )


def validate_cron_expression(expr: str) -> str:
    value = (expr or "").strip()
    if not value:
        return ""
    try:
        build_cron_trigger(value)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid cron expression: {exc}") from exc
    return value


def validate_schedule(enabled: int, expr: str) -> None:
    """A schedule that is on but has no times would never run, so refuse it."""
    if enabled and not expr:
        raise HTTPException(status_code=400, detail="Enter a cron expression, or turn the schedule off")


# rsync options that let a job execute arbitrary commands (locally or on the
# remote). The app supplies its own -e/ssh transport from ssh_port/ssh_key, so
# users must never inject these via the flags or custom_flags fields.
_FORBIDDEN_RSYNC_OPTS = ("-e", "--rsh", "--rsync-path", "--daemon", "--server", "--config")

# Options whose value is a file or directory rsync reads or writes.
_PATH_OPTS = {
    "--backup-dir", "--compare-dest", "--copy-dest", "--early-input", "--exclude-from",
    "--files-from", "--include-from", "--link-dest", "--log-file", "--only-write-batch",
    "--partial-dir", "--password-file", "--read-batch", "--temp-dir", "--write-batch", "-T",
}
# Options whose value is a match pattern, where "/" anchors rather than names a path.
_PATTERN_OPTS = {"--exclude", "--include", "--filter", "-f"}
_FILTER_MERGE = re.compile(r"^(?:merge|dir-merge|\.|:)[^\s_]*[\s_]+(.+)$")


def validate_ssh_port(port: str) -> str:
    """Accept an empty port or a 1-65535 integer; reject anything else."""
    value = (port or "").strip()
    if not value:
        return ""
    if not value.isdigit() or not (1 <= int(value) <= 65535):
        raise HTTPException(status_code=400, detail="ssh_port must be a number between 1 and 65535")
    return value


def validate_rsync_flags(*flag_strings: str) -> None:
    """Reject user-supplied rsync flags that enable command execution."""
    for raw in flag_strings:
        try:
            tokens = shlex.split(raw or "")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"Invalid rsync options: {exc}") from exc
        for token in tokens:
            name = token.split("=", 1)[0]
            short_rsh = token.startswith("-") and not token.startswith("--") and "e" in token[1:]
            if name in _FORBIDDEN_RSYNC_OPTS or short_rsh:
                raise HTTPException(
                    status_code=400,
                    detail=f"rsync option '{name}' is not allowed (configure SSH via the port/key fields instead)",
                )


def validate_non_option_value(field: str, value: str) -> str:
    """Reject values that subprocess consumers could interpret as CLI options."""
    cleaned = (value or "").strip()
    if cleaned.startswith("-"):
        raise HTTPException(status_code=400, detail=f"{field} must not start with '-'")
    return cleaned


def _reject_app_data():
    raise HTTPException(status_code=400, detail="Jobs cannot read or write the app's own data directory or backups")


def _is_app_data(value: str, base: str = "") -> bool:
    path = (Path(base) / value).resolve(strict=False)
    return any(path.is_relative_to(own.resolve()) for own in (DATA_DIR, BACKUP_DIR))


def _contains_app_data(value: str) -> bool:
    path = Path(value).resolve(strict=False)
    return any(own.resolve().is_relative_to(path) for own in (DATA_DIR, BACKUP_DIR))


def validate_job_location(field: str, value: str) -> str:
    """Validate an rsync source or destination, local or remote."""
    cleaned = validate_non_option_value(field, value)
    host, colon, _ = cleaned.partition(":")
    if cleaned.startswith("rsync://"):
        return cleaned
    if colon and "/" not in host:
        validate_remote_host(field, host)
        return cleaned
    # A parent directory would carry the data directory along with it.
    if cleaned and (_is_app_data(cleaned) or _contains_app_data(cleaned)):
        _reject_app_data()
    return cleaned


def validate_remote_host(field: str, value: str) -> str:
    """rsync hands the part after '@' to ssh as its own argument, so that part
    must not look like an option either."""
    cleaned = validate_non_option_value(field, value)
    if re.search(r"\s", cleaned) or cleaned.rpartition("@")[2].startswith("-"):
        raise HTTPException(status_code=400, detail=f"{field} is not a valid host")
    return cleaned


def validate_ssh_key(value: str) -> str:
    """rsync splits its -e command on whitespace and quotes, so a key path that
    contains them could add ssh options such as ProxyCommand."""
    cleaned = validate_non_option_value("ssh_key", value)
    if re.search(r"[\s'\"\\]", cleaned):
        raise HTTPException(status_code=400, detail="ssh_key must not contain spaces, quotes, or backslashes")
    return cleaned


def _validate_flag_paths(flags: str, destination: str) -> None:
    """Keep rsync options and stray path arguments out of the data directory."""
    previous = ""
    for token in shlex.split(flags or ""):
        name, _, value = token.partition("=")
        if not token.startswith("-"):
            name, value = previous, token
            if name not in _PATH_OPTS | _PATTERN_OPTS:
                validate_job_location("custom_flags", token)
        elif not token.startswith("--") and "/" in token:
            name, value = "-T", token[token.index("/"):]

        if name in ("--filter", "-f"):
            merge = _FILTER_MERGE.match(value)
            name, value = "--exclude-from", merge.group(1) if merge else ""
        # Relative option paths are resolved against the destination by rsync.
        if name in _PATH_OPTS and value and (_is_app_data(value) or _is_app_data(value, destination)):
            _reject_app_data()
        previous = token


def validate_job_payload(body: dict) -> dict:
    """Apply security validation to a job payload in place. Returns the body."""
    if "ssh_port" in body:
        body["ssh_port"] = validate_ssh_port(body.get("ssh_port", ""))
    if "ssh_key" in body:
        body["ssh_key"] = validate_ssh_key(body.get("ssh_key", ""))
    if "remote_host" in body:
        body["remote_host"] = validate_remote_host("remote_host", body.get("remote_host", ""))
    if "bandwidth_limit" in body:
        body["bandwidth_limit"] = validate_non_option_value("bandwidth_limit", body.get("bandwidth_limit", ""))
    if "source" in body:
        body["source"] = validate_job_location("source", body.get("source", ""))
    if "destination" in body:
        if body.get("remote_host"):
            body["destination"] = validate_non_option_value("destination", body.get("destination", ""))
        else:
            body["destination"] = validate_job_location("destination", body.get("destination", ""))
    flags = (body.get("flags", ""), body.get("custom_flags", ""))
    validate_rsync_flags(*flags)
    for value in flags:
        _validate_flag_paths(value, body.get("destination") or "")
    return body


def normalize_local_browse_path(path: str) -> str:
    raw = (path or "/").strip() or "/"
    resolved = Path(raw).expanduser().resolve(strict=False)
    resolved_str = str(resolved)

    if BROWSE_ROOTS:
        allowed = False
        for root in BROWSE_ROOTS:
            root_path = Path(root).expanduser().resolve(strict=False)
            try:
                Path(resolved_str).relative_to(root_path)
                allowed = True
                break
            except ValueError:
                continue
        if not allowed:
            raise HTTPException(status_code=403, detail=f"Path is outside allowed browse roots: {resolved_str}")

    return resolved_str
