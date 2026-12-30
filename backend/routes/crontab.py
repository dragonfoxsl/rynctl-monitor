"""
Crontab scanner — reads the system crontab for existing rsync entries.
"""

import logging
import subprocess
import re
import shlex
from pathlib import PurePosixPath

from fastapi import APIRouter, HTTPException, Request

from backend.config import child_env
from backend.database import get_db, log_audit
from backend.models import CrontabImportRequest
from backend.scheduler import schedule_job
from backend.security import require_role
from backend.validation import validate_cron_expression, validate_job_payload

router = APIRouter(prefix="/api", tags=["crontab"])
logger = logging.getLogger(__name__)


@router.get("/crontab")
def crontab(request: Request):
    """Scan the system crontab for lines containing 'rsync'."""
    # These lines can hold credentials, and only these roles can import them.
    require_role(request, "admin", "rsync")
    try:
        result = subprocess.run(
            ["crontab", "-l"], capture_output=True, text=True, timeout=5, env=child_env()
        )
        if result.returncode != 0:
            return {"entries": [], "error": result.stderr.strip()}

        entries = []
        for line in result.stdout.splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "rsync" in line:
                entries.append(line)
        return {"entries": entries}
    except FileNotFoundError:
        return {"entries": [], "error": "crontab not available"}
    except Exception:
        logger.exception("Unexpected crontab scan failure")
        return {"entries": [], "error": "Unable to scan crontab"}


def _split_command(entry: str) -> list[str]:
    """Split a crontab line into words, leaving out trailing output redirection.

    Cron runs lines through a shell and jobs do not, so anything else that needs a
    shell is refused rather than turned into a job with the wrong paths.
    """
    if re.search(r"[$`]", entry):
        raise HTTPException(status_code=400, detail="Entry uses shell variables. Create the job by hand instead")
    lexer = shlex.shlex(entry, posix=True, punctuation_chars="<>|&;")
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        words = list(lexer)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Entry could not be read: {exc}") from exc

    is_operator = re.compile(r"[<>|&;]+").fullmatch
    redirect = next((i for i, word in enumerate(words) if is_operator(word)), len(words))
    tail = words[redirect:]
    if redirect and tail and words[redirect - 1] in ("1", "2") and re.search(r"\s[12]>", entry):
        redirect -= 1  # The file descriptor in "2>/dev/null"
    if any(is_operator(word) and word not in (">", ">>", ">&", "&>", "&>>") for word in tail):
        raise HTTPException(
            status_code=400, detail="Entry runs more than one command. Create the job by hand instead"
        )
    return words[:redirect]


@router.post("/crontab/import")
def import_crontab_entry(payload: CrontabImportRequest, request: Request):
    """Import a single rsync crontab line as a job."""
    user = require_role(request, "admin", "rsync")
    entry = payload.entry
    if not entry:
        raise HTTPException(status_code=400, detail="'entry' is required")

    parts = _split_command(entry)
    rsync_idx = next((i for i, part in enumerate(parts) if PurePosixPath(part).name == "rsync"), None)
    if len(parts) < 7 or rsync_idx is None:
        raise HTTPException(status_code=400, detail="Entry does not look like a cron rsync command")

    cron_expr = validate_cron_expression(" ".join(parts[:5]))
    rsync_parts = parts[rsync_idx + 1:]
    if len(rsync_parts) < 2:
        raise HTTPException(status_code=400, detail="Could not determine source and destination from entry")

    source = rsync_parts[-2]
    destination = rsync_parts[-1]
    flags = []
    custom_flags = []
    for token in rsync_parts[:-2]:
        if token.startswith("-") and not token.startswith("--"):
            flags.append(token)
        else:
            custom_flags.append(token)

    body = {
        "source": source,
        "destination": destination,
        "flags": " ".join(flags) or "-avh",
        "custom_flags": shlex.join(custom_flags),
    }
    validate_job_payload(body)

    conn = get_db()
    try:
        cur = conn.execute(
            """INSERT INTO jobs (name, source, destination, flags, custom_flags,
                   schedule_cron, schedule_enabled, created_by)
               VALUES (?,?,?,?,?,?,?,?)""",
            (
                f"Imported crontab job {source} -> {destination}",
                body["source"],
                body["destination"],
                body["flags"],
                body["custom_flags"],
                cron_expr,
                1,
                user["id"],
            ),
        )
        conn.commit()
        job_id = cur.lastrowid
    finally:
        conn.close()

    schedule_job(job_id, cron_expr)
    log_audit(user, "job_import_crontab", "job", str(job_id), entry)
    return {"ok": True, "job_id": job_id}
