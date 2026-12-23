"""Alert channel routes: which are set up, and a test alert."""

from fastapi import APIRouter, HTTPException, Request

from backend.config import NOTIFY_EVENTS, WEBHOOK_EVENTS
from backend.database import log_audit
from backend.notifications import channel_names, send_test
from backend.security import require_role

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


@router.get("")
def list_channels(request: Request):
    """Names of the channels that are set up. Their addresses and tokens are never returned."""
    require_role(request, "admin")
    return [
        {"channel": name, "events": WEBHOOK_EVENTS if name == "Webhook" else NOTIFY_EVENTS}
        for name in channel_names()
    ]


@router.post("/test")
def test_channels(request: Request):
    """Send a test alert to every channel and report how each one went."""
    user = require_role(request, "admin")
    if not channel_names():
        raise HTTPException(status_code=400, detail="No alert channels are set up")
    results = send_test()
    log_audit(user, "notifications_test", details=", ".join(
        f"{r['channel']}: {'sent' if r['ok'] else 'failed'}" for r in results
    ))
    return results
