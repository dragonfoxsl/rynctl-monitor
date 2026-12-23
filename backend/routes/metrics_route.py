"""
Prometheus-compatible metrics endpoint.
"""

import secrets

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import PlainTextResponse

from backend.config import METRICS_ENABLED, METRICS_TOKEN
from backend.database import get_db
from backend.metrics import metrics
from backend.security import get_current_user

router = APIRouter(tags=["metrics"])


def _may_read_metrics(request: Request) -> bool:
    expected = f"Bearer {METRICS_TOKEN}"
    provided = request.headers.get("Authorization", "")
    if METRICS_TOKEN and secrets.compare_digest(provided.encode(), expected.encode()):
        return True
    return get_current_user(request) is not None


@router.get("/metrics")
@router.get("/api/metrics")
async def prometheus_metrics(request: Request):
    """Return metrics in Prometheus text format to a signed-in user or a RYNCTL_METRICS_TOKEN holder."""
    if not METRICS_ENABLED:
        return PlainTextResponse("# Metrics disabled\n", status_code=404)
    if not _may_read_metrics(request):
        raise HTTPException(status_code=401, detail="Sign in or send the metrics token")

    # Refresh DB-derived gauges
    try:
        conn = get_db()
        try:
            metrics.set_gauge("rynctl_jobs_total", conn.execute("SELECT COUNT(*) AS c FROM jobs").fetchone()["c"])
            metrics.set_gauge("rynctl_jobs_scheduled", conn.execute("SELECT COUNT(*) AS c FROM jobs WHERE schedule_enabled=1").fetchone()["c"])

            rs = conn.execute("""
                SELECT
                    COUNT(*) AS total,
                    SUM(CASE WHEN status='success' THEN 1 ELSE 0 END) AS ok,
                    SUM(CASE WHEN status='failed' THEN 1 ELSE 0 END) AS fail,
                    SUM(CASE WHEN status='running' THEN 1 ELSE 0 END) AS running,
                    COALESCE(SUM(bytes_transferred),0) AS bytes
                FROM job_runs
            """).fetchone()
            metrics.set_gauge("rynctl_runs_total", rs["total"] or 0)
            metrics.set_gauge("rynctl_runs_success", rs["ok"] or 0)
            metrics.set_gauge("rynctl_runs_failed", rs["fail"] or 0)
            metrics.set_gauge("rynctl_runs_running", rs["running"] or 0)
            metrics.set_gauge("rynctl_bytes_transferred_total", rs["bytes"] or 0)

            metrics.set_gauge("rynctl_users_total", conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"])
            metrics.set_gauge("rynctl_sessions_active", conn.execute("SELECT COUNT(*) AS c FROM sessions WHERE expires_at > datetime('now')").fetchone()["c"])
        finally:
            conn.close()
    except Exception:
        pass

    return PlainTextResponse(metrics.export(), media_type="text/plain; version=0.0.4")
