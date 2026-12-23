"""
Health check endpoint — verifies DB connectivity and scheduler status.
"""

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from backend.database import get_db
from backend.job_runner import workers_alive
from backend.scheduler import scheduler

router = APIRouter(tags=["health"])


@router.get("/api/health")
async def health():
    """Public health check. Returns 503 when degraded, so Docker and uptime checks notice."""
    checks = {"db": False, "scheduler": False, "workers": workers_alive()}

    # DB connectivity
    try:
        conn = get_db()
        try:
            conn.execute("SELECT 1 FROM users LIMIT 1").fetchone()
            checks["db"] = True
        finally:
            conn.close()
    except Exception:
        pass

    # Scheduler running
    checks["scheduler"] = scheduler.running

    ok = all(checks.values())
    return JSONResponse(
        {"status": "healthy" if ok else "degraded", "checks": checks}, status_code=200 if ok else 503
    )
