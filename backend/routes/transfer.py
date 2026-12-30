"""
Job import/export, SSH connection test, and file browser routes.
"""

import logging
import os
import subprocess
import shlex

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from backend.config import child_env
from backend.database import get_db, log_audit
from backend.models import BrowseRequest, JobsImportRequest, SSHTestRequest
from backend.security import require_auth, require_role
from backend.scheduler import schedule_job
from backend.ssh import ssh_options
from backend.validation import (
    normalize_local_browse_path,
    validate_cron_expression,
    validate_job_payload,
    validate_non_option_value,
    validate_remote_host,
    validate_ssh_key,
    validate_ssh_port,
)

router = APIRouter(prefix="/api", tags=["transfer"])
logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Import / Export jobs as JSON
# ---------------------------------------------------------------------------

@router.get("/jobs/export")
async def export_jobs(request: Request):
    """Export all jobs as a JSON array (admin only)."""
    require_role(request, "admin")
    conn = get_db()
    try:
        rows = conn.execute("SELECT * FROM jobs ORDER BY id").fetchall()
        jobs = []
        for r in rows:
            d = dict(r)
            # Remove internal fields not needed for import
            d.pop("id", None)
            d.pop("created_by", None)
            d.pop("created_at", None)
            d.pop("updated_at", None)
            d.pop("stale_alerted_at", None)
            jobs.append(d)
        return JSONResponse(
            content={"version": 1, "jobs": jobs},
            headers={"Content-Disposition": "attachment; filename=rynctl_jobs_export.json"},
        )
    finally:
        conn.close()


@router.post("/jobs/import")
async def import_jobs(payload: JobsImportRequest, request: Request):
    """
    Import jobs from a JSON payload (admin only).
    Expects { "jobs": [...] } format from the export endpoint.
    Skips jobs whose name already exists.
    """
    user = require_role(request, "admin")
    jobs_data = payload.jobs

    # Check everything before saving anything, and start schedules only once the
    # jobs are saved. A refused import must not leave a schedule behind.
    checked = []
    for job_payload in jobs_data:
        j = job_payload.model_dump()
        name = j["name"] or ""
        try:
            j["schedule_cron"] = validate_cron_expression(j["schedule_cron"])
        except HTTPException as exc:
            raise HTTPException(status_code=400, detail=f"Job '{name}': {exc.detail}") from exc
        # Older exports can hold a schedule that is on but has no times.
        if not j["schedule_cron"]:
            j["schedule_enabled"] = 0
        checked.append(j)

    conn = get_db()
    schedules = []
    created = 0
    skipped = 0
    try:
        for j in checked:
            name = j["name"]
            if not name or not j["source"] or not j["destination"]:
                skipped += 1
                continue

            # Skip duplicates
            existing = conn.execute("SELECT id FROM jobs WHERE name = ?", (name,)).fetchone()
            if existing:
                skipped += 1
                continue

            # Skip jobs carrying unsafe ssh_port/flags rather than aborting the batch
            try:
                validate_job_payload(j)
            except HTTPException:
                skipped += 1
                continue
            cur = conn.execute(
                """INSERT INTO jobs (name, source, destination, remote_host, ssh_port, ssh_key,
                       flags, exclude_patterns, bandwidth_limit, custom_flags, tags,
                       schedule_cron, schedule_enabled, retry_max, retry_delay, max_runtime,
                       alert_after_days, created_by)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    name, j["source"], j["destination"], j["remote_host"], j["ssh_port"], j["ssh_key"],
                    j["flags"], j["exclude_patterns"], j["bandwidth_limit"], j["custom_flags"], j["tags"],
                    j["schedule_cron"], j["schedule_enabled"], j["retry_max"], j["retry_delay"],
                    j["max_runtime"], j["alert_after_days"], user["id"],
                ),
            )
            if j["schedule_enabled"]:
                schedules.append((cur.lastrowid, j["schedule_cron"]))
            created += 1

        conn.commit()
    finally:
        conn.close()

    for job_id, cron in schedules:
        schedule_job(job_id, cron)

    log_audit(user, "jobs_import", details=f"Imported {created}, skipped {skipped}")
    return {"ok": True, "created": created, "skipped": skipped}


# ---------------------------------------------------------------------------
# SSH connection test
# ---------------------------------------------------------------------------

@router.post("/ssh/test")
def test_ssh(payload: SSHTestRequest, request: Request):
    """
    Test SSH connectivity to a remote host. Not async, so a slow server only holds
    up its own worker thread instead of the whole app.
    Expects { host, port?, key? } — runs `ssh -o ConnectTimeout=5 host echo ok`.
    """
    require_role(request, "admin", "rsync")
    host = payload.host.strip()
    if not host:
        raise HTTPException(status_code=400, detail="'host' is required")

    port = payload.port
    key = payload.key
    host = validate_remote_host("host", host)
    port = validate_ssh_port(port)
    key = validate_ssh_key(key)

    cmd = ["ssh", *ssh_options(), "-o", "ConnectTimeout=5"]
    if port and port != "22":
        cmd.extend(["-p", str(port)])
    if key:
        cmd.extend(["-i", key])
    cmd.extend(["--", host, "echo", "rynctl-ok"])

    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=10, env=child_env())
        if result.returncode == 0 and "rynctl-ok" in result.stdout:
            return {"ok": True, "message": f"Connected to {host} successfully"}
        return {
            "ok": False,
            "message": result.stderr.strip() or f"SSH exited with code {result.returncode}",
        }
    except subprocess.TimeoutExpired:
        return {"ok": False, "message": "Connection timed out after 10 seconds"}
    except FileNotFoundError:
        return {"ok": False, "message": "SSH client not found on server"}
    except Exception:
        logger.exception("Unexpected SSH connection test failure")
        return {"ok": False, "message": "Unable to test SSH connection"}


# ---------------------------------------------------------------------------
# File browser (local or remote via SSH)
# ---------------------------------------------------------------------------

@router.post("/browse")
def browse_path(payload: BrowseRequest, request: Request):
    """
    List directory contents for the file browser.
    Expects { path, host?, port?, key? }.
    If host is provided, lists remote directory via SSH ls.
    Otherwise lists local server directory.
    """
    require_role(request, "admin", "rsync")
    path = payload.path or "/"
    host = payload.host
    port = payload.port
    key = payload.key

    if host:
        host = validate_remote_host("host", host)
        port = validate_ssh_port(port)
        key = validate_ssh_key(key)
        path = validate_non_option_value("path", path)
        # Remote listing via SSH
        # Use ls -1pa to get entries with / suffix for directories
        ls_cmd = f"ls -1pa -- {shlex.quote(path)} 2>/dev/null"
        cmd = ["ssh", *ssh_options(), "-o", "ConnectTimeout=5"]
        if port and port != "22":
            cmd.extend(["-p", str(port)])
        if key:
            cmd.extend(["-i", key])
        cmd.extend(["--", host, ls_cmd])

        try:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=10, env=child_env())
            if result.returncode != 0:
                return {"ok": False, "message": result.stderr.strip() or "Failed to list directory",
                        "entries": [], "path": path}
            entries = _parse_ls_output(result.stdout, path)
            return {"ok": True, "entries": entries, "path": path}
        except subprocess.TimeoutExpired:
            return {"ok": False, "message": "Timed out listing remote directory",
                    "entries": [], "path": path}
        except Exception:
            logger.exception("Unexpected remote browse failure")
            return {"ok": False, "message": "Unable to list remote directory", "entries": [], "path": path}
    else:
        # Local listing
        path = normalize_local_browse_path(path)
        if not os.path.isdir(path):
            return {"ok": False, "message": f"Not a directory: {path}",
                    "entries": [], "path": path}
        try:
            entries = []
            # Add parent directory entry
            parent = os.path.dirname(path.rstrip("/"))
            if parent and parent != path:
                entries.append({"name": "..", "is_dir": True, "path": parent + "/"})
            for name in sorted(os.listdir(path)):
                full = os.path.join(path, name)
                is_dir = os.path.isdir(full)
                entries.append({
                    "name": name,
                    "is_dir": is_dir,
                    "path": (full + "/") if is_dir else full,
                })
            return {"ok": True, "entries": entries, "path": path}
        except PermissionError:
            return {"ok": False, "message": f"Permission denied: {path}",
                    "entries": [], "path": path}
        except Exception:
            logger.exception("Unexpected local browse failure")
            return {"ok": False, "message": "Unable to list local directory", "entries": [], "path": path}


def _parse_ls_output(output, base_path):
    """Parse `ls -1pa` output into entry dicts."""
    base = base_path.rstrip("/") + "/"
    entries = []
    for line in output.strip().splitlines():
        line = line.strip()
        if not line or line == "./" :
            continue
        is_dir = line.endswith("/")
        name = line.rstrip("/")
        if name == "..":
            parent = os.path.dirname(base_path.rstrip("/"))
            entries.insert(0, {"name": "..", "is_dir": True, "path": (parent or "/") + "/"})
        else:
            full = base + name
            entries.append({
                "name": name,
                "is_dir": is_dir,
                "path": (full + "/") if is_dir else full,
            })
    return entries


# ---------------------------------------------------------------------------
# Audit log viewer
# ---------------------------------------------------------------------------

@router.get("/audit")
async def get_audit_log(request: Request):
    """Return the 100 most recent audit log entries (admin only)."""
    require_role(request, "admin")
    conn = get_db()
    try:
        rows = conn.execute(
            "SELECT * FROM audit_log ORDER BY id DESC LIMIT 100"
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()
