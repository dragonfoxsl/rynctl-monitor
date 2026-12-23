"""
Crontab scanner — reads the system crontab for existing rsync entries.
"""

import logging
import subprocess
import shlex

from fastapi import APIRouter, HTTPException, Request

from backend.database import get_db, log_audit
from backend.models import CrontabImportRequest
from backend.scheduler import schedule_job
from backend.security import require_auth, require_role
from backend.validation import validate_cron_expression, validate_job_payload

router = APIRouter(prefix="/api", tags=["crontab"])
logger = logging.getLogger(__name__)


@router.get("/crontab")
def crontab(request: Request):
    """Scan the system crontab for lines containing 'rsync'."""
    require_auth(request)
    try:
        result = subprocess.run(
            ["crontab", "-l"], capture_output=True, text=True, timeout=5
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


@router.post("/crontab/import")
def import_crontab_entry(payload: CrontabImportRequest, request: Request):
    """Import a single rsync crontab line as a job."""
    user = require_role(request, "admin", "rsync")
    entry = payload.entry
    if not entry:
        raise HTTPException(status_code=400, detail="'entry' is required")

    try:
        parts = shlex.split(entry)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Entry could not be read: {exc}") from exc
    if len(parts) < 7 or "rsync" not in parts:
        raise HTTPException(status_code=400, detail="Entry does not look like a cron rsync command")

    cron_expr = validate_cron_expression(" ".join(parts[:5]))
    rsync_idx = parts.index("rsync")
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
        "custom_flags": " ".join(custom_flags),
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
