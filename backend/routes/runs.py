"""
Run history routes — recent runs across all jobs, and log retrieval.
"""

import logging
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request

from backend.database import LOGS_DIR, get_db
from backend.rsync import read_tail
from backend.security import require_auth

router = APIRouter(prefix="/api/runs", tags=["runs"])
logger = logging.getLogger(__name__)


@router.get("/recent")
async def recent_runs(request: Request):
    """Return the 25 most recent runs across all jobs."""
    require_auth(request)
    conn = get_db()
    try:
        rows = conn.execute("""
            SELECT jr.*, j.name AS job_name
            FROM job_runs jr JOIN jobs j ON jr.job_id = j.id
            ORDER BY jr.id DESC LIMIT 25
        """).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


@router.get("")
async def list_runs(
    request: Request,
    job_id: int | None = None,
    status: Literal["success", "failed", "running"] | None = None,
    q: str = "",
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    """Return one page of runs, newest first, with the total that match the filters."""
    require_auth(request)
    where, args = ["1 = 1"], []
    if job_id is not None:
        where.append("jr.job_id = ?")
        args.append(job_id)
    if status:
        where.append("jr.status = ?")
        args.append(status)
    if q.strip():
        where.append("instr(lower(j.name), lower(?)) > 0")
        args.append(q.strip())
    source = f"FROM job_runs jr JOIN jobs j ON jr.job_id = j.id WHERE {' AND '.join(where)}"
    conn = get_db()
    try:
        total = conn.execute(f"SELECT COUNT(*) {source}", args).fetchone()[0]
        rows = conn.execute(
            f"SELECT jr.*, j.name AS job_name {source} ORDER BY jr.id DESC LIMIT ? OFFSET ?",
            [*args, limit, offset],
        ).fetchall()
        return {"total": total, "runs": [dict(r) for r in rows]}
    finally:
        conn.close()


@router.get("/{run_id}/log")
async def run_log(run_id: int, request: Request):
    """Return the log file contents for a specific run (the last 50KB)."""
    require_auth(request)
    conn = get_db()
    try:
        run = conn.execute(
            "SELECT log_file, status FROM job_runs WHERE id = ?", (run_id,)
        ).fetchone()
        if not run:
            raise HTTPException(status_code=404, detail="Run not found")
    finally:
        conn.close()

    # Only the name counts: a restored database could point anywhere.
    log_file = LOGS_DIR / Path(run["log_file"] or "").name
    if not log_file.is_file():
        return {"content": "", "status": run["status"]}

    try:
        return {"content": read_tail(log_file, 50_000), "status": run["status"]}
    except Exception:
        logger.exception("Unexpected failure reading run %d log", run_id)
        return {"content": "Unable to read log", "status": run["status"]}
