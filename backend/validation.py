"""
Validation helpers for cron expressions and local path browsing.
"""

import os
import pwd
import re
import shlex
from pathlib import Path

from fastapi import HTTPException
from apscheduler.triggers.combining import OrTrigger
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


def build_cron_trigger(expr: str) -> CronTrigger | OrTrigger:
    """Build a trigger from a standard five-field cron expression.

    As in cron, a day of month and a weekday that are both set mean either one,
    unless one of them starts with "*".
    """
    parts = expr.split()
    if len(parts) != 5:
        raise ValueError(f"Wrong number of fields; got {len(parts)}, expected 5")
    minute, hour, day, month, weekday = parts
    time = {"minute": minute, "hour": hour, "month": month}
    day_of_week = _cron_weekdays(weekday)
    if day.startswith("*") or weekday.startswith("*"):
        return CronTrigger(**time, day=day, day_of_week=day_of_week)
    return OrTrigger([CronTrigger(**time, day=day), CronTrigger(**time, day_of_week=day_of_week)])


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
# --old-args lets the remote shell interpret paths, and "--" would turn the
# app's own options after it into file names.
_FORBIDDEN_RSYNC_OPTS = (
    "-e", "--rsh", "--rsync-path", "--daemon", "--server", "--config", "--old-args", "--",
)

# Options whose value is a file or directory rsync reads or writes. rsync looks
# for a relative one in the destination or in the app's working directory.
_DEST_PATH_OPTS = {
    "--backup-dir", "--compare-dest", "--copy-dest", "--link-dest", "--partial-dir", "--temp-dir", "-T",
}
_CWD_PATH_OPTS = {
    "--early-input", "--exclude-from", "--files-from", "--include-from", "--log-file",
    "--only-write-batch", "--password-file", "--read-batch", "--write-batch",
}
_FILTER_OPTS = {"--filter", "-f"}
# Every other option that takes a value, so that "--timeout 300" is not read as a path.
_VALUE_OPTS = _DEST_PATH_OPTS | _CWD_PATH_OPTS | _FILTER_OPTS | {
    "-B", "-@", "--address", "--block-size", "--bwlimit", "--checksum-choice", "--checksum-seed", "--chmod",
    "--chown", "--compress-choice", "--compress-level", "--contimeout", "--debug", "--exclude", "--groupmap",
    "--iconv", "--include", "--info", "--log-file-format", "--max-alloc", "--max-delete", "--max-size",
    "--min-size", "--modify-window", "--out-format", "--outbuf", "--port", "--protocol", "--skip-compress",
    "--sockopts", "--stop-after", "--stop-at", "--suffix", "--timeout", "--usermap",
}
_FILTER_MERGE = re.compile(r"^(?:merge|dir-merge|\.|:)[^\s_]*[\s_]+(.+)$")
# A group of short options ends at the first one that takes a value: -avT/tmp or -avT /tmp
_SHORT_WITH_VALUE = re.compile(r"-[^-TBMef@][^TBMef@]*([TBMef@])=?(.*)|-([TBMef@])=?(.*)", re.DOTALL)


def validate_ssh_port(port: str) -> str:
    """Accept an empty port or a 1-65535 integer; reject anything else."""
    value = (port or "").strip()
    if not value:
        return ""
    if not value.isdigit() or not (1 <= int(value) <= 65535):
        raise HTTPException(status_code=400, detail="ssh_port must be a number between 1 and 65535")
    return value


def _split_flags(raw: str) -> list[str]:
    """Split a flags field into words, adding the options that -M passes on to the
    other side. In a local copy that other side is this machine too."""
    try:
        words = shlex.split(raw or "")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid rsync options: {exc}") from exc
    tokens = []
    for word in words:
        short = _SHORT_WITH_VALUE.fullmatch(word)
        if word.startswith("--remote-option="):
            word = word.partition("=")[2]
        elif short and "M" in (short[1], short[3]):
            word = short[2] or short[4] or ""
        elif word == "--remote-option":
            word = ""
        if word:  # An empty one is followed by the passed-on option as its own word
            tokens.append(word)
    return tokens


def validate_rsync_flags(*flag_strings: str) -> None:
    """Reject user-supplied rsync flags that enable command execution."""
    for raw in flag_strings:
        for token in _split_flags(raw):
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


_APP_DIR = Path(__file__).resolve().parent.parent
# ssh finds its folder through the user database, not $HOME.
_SSH_DIRS = [(Path(home) / ".ssh").resolve() for home in {
    str(Path.home()), *(user.pw_dir for user in pwd.getpwall() if user.pw_uid == os.getuid())
}]
# /proc shows the app's environment, which holds its secrets. The SSH folder holds
# private keys and a config file that can run commands.
_SYSTEM = [Path("/proc"), _APP_DIR, *_SSH_DIRS]


def _reject_private_path(path: Path, is_destination: bool = False) -> None:
    """Refuse a path the app keeps to itself, following any symlinks in it."""
    path = path.resolve(strict=False)
    # A parent directory would carry the data directory along with it.
    app_data = (DATA_DIR.resolve(), BACKUP_DIR.resolve())
    if any(path.is_relative_to(own) or own.is_relative_to(path) for own in app_data):
        raise HTTPException(status_code=400, detail="Jobs cannot read or write the app's own data directory or backups")
    # Copying from a parent stays possible, for backups of a whole home directory.
    if any(path.is_relative_to(own) or (is_destination and own.is_relative_to(path)) for own in _SYSTEM):
        raise HTTPException(
            status_code=400, detail="Jobs cannot use /proc, the SSH folder, or the app's own program files"
        )


def validate_job_location(field: str, value: str) -> str:
    """Validate an rsync source or destination, local or remote."""
    cleaned = validate_non_option_value(field, value)
    host, colon, _ = cleaned.partition(":")
    if cleaned.startswith("rsync://"):
        return cleaned
    if colon and "/" not in host:
        validate_remote_host(field, host)
        if not host:
            raise HTTPException(status_code=400, detail=f"{field} is missing a host before ':'")
        return cleaned
    if cleaned:
        _reject_private_path(Path(cleaned), is_destination=field == "destination")
    return cleaned


def validate_remote_host(field: str, value: str) -> str:
    """rsync hands the part after '@' to ssh as its own argument, so that part
    must not look like an option either. With a slash before the ':', rsync would
    take the whole location for a local path."""
    cleaned = validate_non_option_value(field, value)
    if re.search(r"[\s/]", cleaned) or cleaned.rpartition("@")[2].startswith("-"):
        raise HTTPException(status_code=400, detail=f"{field} is not a valid host")
    return cleaned


def validate_ssh_key(value: str) -> str:
    """rsync splits its -e command on whitespace and quotes, so a key path that
    contains them could add ssh options such as ProxyCommand."""
    cleaned = validate_non_option_value("ssh_key", value)
    if re.search(r"[\s'\"\\]", cleaned):
        raise HTTPException(status_code=400, detail="ssh_key must not contain spaces, quotes, or backslashes")
    return cleaned


def _flag_values(flags: str):
    """Yield (option, value) for each option that has a value, and ("", word) for stray arguments."""
    tokens = iter(_split_flags(flags))
    for token in tokens:
        if not token.startswith("-"):
            yield "", token
            continue
        name, equals, value = token.partition("=")
        if not token.startswith("--"):
            short = _SHORT_WITH_VALUE.fullmatch(token)
            if not short:
                continue
            name, value = f"-{short[1] or short[3]}", short[2] or short[4]
            equals = value
        if not equals and name in _VALUE_OPTS:
            value = next(tokens, "")
        yield name, value


def _validate_flag_paths(flags: str, destination: str) -> None:
    """Keep rsync options and stray path arguments away from the app's own files.
    The destination is empty when it is on another machine."""
    for name, value in _flag_values(flags):
        if not name:
            validate_job_location("custom_flags", value)
        elif name in _FILTER_OPTS:
            if merge := _FILTER_MERGE.match(value):
                _reject_private_path(Path(merge[1]))
        elif name in _CWD_PATH_OPTS and value:
            _reject_private_path(Path(value))
        elif name in _DEST_PATH_OPTS and value and (destination or value.startswith("/")):
            _reject_private_path(Path(destination) / value)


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
    destination = body.get("destination") or ""
    if body.get("remote_host") or ":" in destination.split("/")[0]:
        destination = ""
    for value in flags:
        _validate_flag_paths(value, destination)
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
