"""
Job CRUD routes — list, create, update, delete, run, preview, and per-job runs.
Includes tags support and retry configuration.
"""

import shlex

from fastapi import APIRouter, HTTPException, Request

from backend.config import JOB_TIMEOUT_SECS
from backend.database import get_db, log_audit
from backend.job_runner import (
    DRY_RUN,
    enqueue_job,
    queued_jobs,
    release_job_deletion,
    reserve_job_deletion,
    stop_job,
)
from backend.models import JobPayload
from backend.rsync import build_rsync_command
from backend.scheduler import next_runs, schedule_job, unschedule_job
from backend.security import require_auth, require_role
from backend.stale import stale_jobs
from backend.validation import validate_cron_expression, validate_job_payload, validate_schedule

router = APIRouter(prefix="/api/jobs", tags=["jobs"])

# Fields that can be set/updated on a job
_UPDATABLE = [
    "name", "source", "destination", "remote_host", "ssh_port", "ssh_key",
    "flags", "exclude_patterns", "bandwidth_limit", "custom_flags", "tags",
    "schedule_cron", "schedule_enabled", "retry_max", "retry_delay", "max_runtime", "alert_after_days",
]


@router.get("")
async def list_jobs(request: Request, tag: str = None):
    """List all jobs. Optionally filter by tag."""
    require_auth(request)
    # Read before opening a connection: a restore holds the runner lock while it
    # waits for open connections to close.
    active = set(queued_jobs())
    upcoming = next_runs()
    conn = get_db()
    try:
        rows = conn.execute("""
            SELECT j.*,
                   (SELECT status FROM job_runs WHERE job_id = j.id AND dry_run = 0 ORDER BY id DESC LIMIT 1) AS last_status,
                   (SELECT started_at FROM job_runs WHERE job_id = j.id AND dry_run = 0 ORDER BY id DESC LIMIT 1) AS last_run,
                   (SELECT COUNT(*) FROM job_runs WHERE job_id = j.id AND dry_run = 0) AS total_runs,
                   (SELECT COALESCE(SUM(bytes_transferred), 0) FROM job_runs WHERE job_id = j.id AND dry_run = 0) AS total_data
            FROM jobs j ORDER BY j.id DESC
        """).fetchall()
        stale = {job["id"] for job in stale_jobs(conn)}
        result = [
            {**dict(r), "active": r["id"] in active, "next_run": upcoming.get(r["id"]), "stale": r["id"] in stale}
            for r in rows
        ]

        # Filter by tag if specified
        if tag:
            tag = tag.lower().strip()
            result = [j for j in result if tag in (j.get("tags") or "").lower()]

        return result
    finally:
        conn.close()


@router.get("/tags")
async def list_tags(request: Request):
    """Return all unique tags used across jobs."""
    require_auth(request)
    conn = get_db()
    try:
        rows = conn.execute("SELECT tags FROM jobs WHERE tags != ''").fetchall()
        all_tags = set()
        for r in rows:
            for t in r["tags"].split(","):
                t = t.strip()
                if t:
                    all_tags.add(t)
        return sorted(all_tags)
    finally:
        conn.close()


@router.post("")
async def create_job(payload: JobPayload, request: Request):
    """Create a new rsync job. Requires admin or rsync role."""
    user = require_role(request, "admin", "rsync")
    body = payload.model_dump()
    body["schedule_cron"] = validate_cron_expression(body.get("schedule_cron", ""))
    validate_job_payload(body)

    for f in ["name", "source", "destination"]:
        if not body.get(f):
            raise HTTPException(status_code=400, detail=f"'{f}' is required")
    validate_schedule(body["schedule_enabled"], body["schedule_cron"])

    conn = get_db()
    try:
        cur = conn.execute(
            """INSERT INTO jobs (name, source, destination, remote_host, ssh_port, ssh_key,
                   flags, exclude_patterns, bandwidth_limit, custom_flags, tags,
                   schedule_cron, schedule_enabled, retry_max, retry_delay, max_runtime,
                   alert_after_days, created_by)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                body["name"], body["source"], body["destination"],
                body.get("remote_host", ""), body.get("ssh_port", ""),
                body.get("ssh_key", ""), body.get("flags", "-avh"),
                body.get("exclude_patterns", ""), body.get("bandwidth_limit", ""),
                body.get("custom_flags", ""), body.get("tags", ""),
                body.get("schedule_cron", ""), body.get("schedule_enabled", 0),
                body.get("retry_max", 0), body.get("retry_delay", 30),
                body.get("max_runtime", JOB_TIMEOUT_SECS), body["alert_after_days"],
                user["id"],
            ),
        )
        conn.commit()
        job_id = cur.lastrowid

        job = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    finally:
        conn.close()

    if job["schedule_enabled"] and job["schedule_cron"]:
        schedule_job(job_id, job["schedule_cron"])

    log_audit(user, "job_create", "job", str(job_id), f"Created job '{body['name']}'")
    return dict(job)


@router.get("/{job_id}")
async def get_job(job_id: int, request: Request):
    require_auth(request)
    conn = get_db()
    try:
        job = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        return dict(job)
    finally:
        conn.close()


@router.put("/{job_id}")
async def update_job(job_id: int, payload: JobPayload, request: Request):
    """Update job fields and reschedule if cron settings changed."""
    user = require_role(request, "admin", "rsync")
    body = payload.model_dump(exclude_unset=True)
    if "schedule_cron" in body:
        body["schedule_cron"] = validate_cron_expression(body.get("schedule_cron", ""))
    validate_job_payload(body)

    conn = get_db()
    try:
        existing = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Job not found")
        sched_enabled = body.get("schedule_enabled", existing["schedule_enabled"])
        sched_cron = body.get("schedule_cron", existing["schedule_cron"])
        if {"schedule_enabled", "schedule_cron"} & body.keys():
            validate_schedule(sched_enabled, sched_cron)

        sets = []
        vals = []
        for key in _UPDATABLE:
            if key in body:
                sets.append(f"{key} = ?")
                vals.append(body[key])

        if sets:
            sets.append("updated_at = datetime('now')")
            vals.append(job_id)
            conn.execute(f"UPDATE jobs SET {', '.join(sets)} WHERE id = ?", vals)
            conn.commit()

        job = dict(conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone())
    finally:
        conn.close()

    if sched_enabled and sched_cron:
        schedule_job(job_id, sched_cron)
    else:
        unschedule_job(job_id)

    log_audit(user, "job_update", "job", str(job_id), f"Updated job '{job['name']}'")
    return job


@router.delete("/{job_id}")
async def delete_job(job_id: int, request: Request):
    user = require_role(request, "admin", "rsync")
    if not reserve_job_deletion(job_id):
        raise HTTPException(status_code=409, detail="Queued or running jobs cannot be deleted")
    try:
        conn = get_db()
        try:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute("SELECT id, name FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if not existing:
                raise HTTPException(status_code=404, detail="Job not found")
            running = conn.execute(
                "SELECT 1 FROM job_runs WHERE job_id = ? AND status = 'running' LIMIT 1",
                (job_id,),
            ).fetchone()
            if running:
                raise HTTPException(status_code=409, detail="Queued or running jobs cannot be deleted")
            conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
            conn.commit()
        finally:
            conn.close()
        unschedule_job(job_id)
    finally:
        release_job_deletion(job_id)

    log_audit(user, "job_delete", "job", str(job_id), f"Deleted job '{existing['name']}'")
    return {"ok": True}


def _start(job_id: int, source: str) -> tuple[str, int]:
    """Queue a job and return its name and the id of its latest run so far."""
    conn = get_db()
    try:
        job = conn.execute(
            "SELECT name, (SELECT MAX(id) FROM job_runs WHERE job_id = jobs.id) AS last_run FROM jobs WHERE id = ?",
            (job_id,),
        ).fetchone()
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
    finally:
        conn.close()

    state = enqueue_job(job_id, source=source)
    if state == "running":
        raise HTTPException(status_code=409, detail="Job is already running")
    if state == "queued":
        raise HTTPException(status_code=409, detail="Job is already queued")
    return job["name"], job["last_run"] or 0


@router.post("/{job_id}/run")
async def run_job(job_id: int, request: Request):
    """Trigger an immediate rsync run in a background thread."""
    user = require_role(request, "admin", "rsync")
    name, _ = _start(job_id, "manual")
    log_audit(user, "job_run", "job", str(job_id), f"Manual run of '{name}'")
    return {"ok": True, "message": "Job queued"}


@router.post("/{job_id}/dry-run")
async def dry_run_job(job_id: int, request: Request):
    """Show what a run would change without changing anything.

    The dry run is the job's first run with an id above `after`."""
    user = require_role(request, "admin", "rsync")
    name, after = _start(job_id, DRY_RUN)
    log_audit(user, "job_dry_run", "job", str(job_id), f"Dry run of '{name}'")
    return {"ok": True, "after": after}


@router.post("/{job_id}/stop")
async def stop_job_run(job_id: int, request: Request):
    """Stop the current run, or cancel a queued run or pending retry."""
    user = require_role(request, "admin", "rsync")
    conn = get_db()
    try:
        job = conn.execute("SELECT name FROM jobs WHERE id = ?", (job_id,)).fetchone()
    finally:
        conn.close()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    state = stop_job(job_id)
    if state == "idle":
        raise HTTPException(status_code=409, detail="Job is not running")
    log_audit(user, "job_stop", "job", str(job_id), f"Stopped '{job['name']}'")
    return {"ok": True, "state": state}


@router.get("/{job_id}/preview")
async def preview_job(job_id: int, request: Request):
    """Return the rsync command that would be executed for this job."""
    require_auth(request)
    conn = get_db()
    try:
        job = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        cmd = build_rsync_command(dict(job))
        return {"command": shlex.join(cmd)}
    finally:
        conn.close()


@router.get("/{job_id}/runs")
async def job_runs(job_id: int, request: Request):
    """List the 50 most recent runs for a specific job."""
    require_auth(request)
    conn = get_db()
    try:
        rows = conn.execute(
            "SELECT * FROM job_runs WHERE job_id = ? ORDER BY id DESC LIMIT 50",
            (job_id,),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()
