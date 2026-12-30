"""
FastAPI middleware — API rate limiting and request logging.
"""

import hashlib
import logging
import secrets
import time
from collections import defaultdict

from fastapi import HTTPException, Request, Response
from starlette.middleware.base import BaseHTTPMiddleware

from backend.config import RATE_LIMIT_RPM, SECURE_COOKIES
from backend.security import get_csrf_token_for_session, get_current_user, unsign_token

logger = logging.getLogger(__name__)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Attach standard security headers to every response."""

    # Allow same-origin assets + inline styles (the SPA uses inline style attrs).
    _CSP = (
        "default-src 'self'; "
        "img-src 'self' data:; "
        "style-src 'self' 'unsafe-inline'; "
        "script-src 'self'; "
        "connect-src 'self'; "
        "frame-ancestors 'none'; "
        "base-uri 'self'; "
        "form-action 'self'"
    )

    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault("Content-Security-Policy", self._CSP)
        if request.url.path.startswith("/api"):
            response.headers.setdefault("Cache-Control", "no-store")
        if SECURE_COOKIES:
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        return response


class RateLimitMiddleware(BaseHTTPMiddleware):
    """
    Simple sliding-window rate limiter per signed-in session, or per IP address before sign-in.
    Sessions count separately because everyone behind one reverse proxy shares an address.
    Only applies to /api/* routes. Returns 429 when exceeded.
    """

    def __init__(self, app, rpm: int = RATE_LIMIT_RPM):
        super().__init__(app)
        self.rpm = rpm
        self.window = 60  # seconds
        self._hits: dict[str, list[float]] = defaultdict(list)

    async def dispatch(self, request: Request, call_next):
        # Only rate-limit API endpoints
        if not request.url.path.startswith("/api"):
            return await call_next(request)

        # Only cookies this server signed count, so made-up tokens cannot dodge the limit.
        session = unsign_token(request.cookies.get("session_token"))
        # Sign-in is always counted by address, or an old cookie would allow extra guesses.
        if session and request.url.path != "/api/auth/login":
            client = f"session:{hashlib.sha256(session.encode()).hexdigest()}"
        else:
            client = request.client.host if request.client else "unknown"
        now = time.time()
        cutoff = now - self.window

        # Prune stale entries across all IPs so idle clients don't leak memory
        for ip in list(self._hits.keys()):
            recent = [t for t in self._hits[ip] if t > cutoff]
            if recent:
                self._hits[ip] = recent
            else:
                del self._hits[ip]

        self._hits[client].append(now)

        if len(self._hits[client]) > self.rpm:
            logger.warning("Rate limit exceeded for %s", client[:20])
            return Response(
                content='{"detail":"Rate limit exceeded. Try again later."}',
                status_code=429,
                media_type="application/json",
                headers={"Retry-After": str(self.window)},
            )

        return await call_next(request)


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    """Log each API request with method, path, status, and duration."""

    async def dispatch(self, request: Request, call_next):
        if not request.url.path.startswith("/api"):
            return await call_next(request)

        start = time.time()
        response = await call_next(request)
        duration_ms = (time.time() - start) * 1000

        logger.info(
            "%s %s %d %.1fms",
            request.method,
            request.url.path,
            response.status_code,
            duration_ms,
        )
        return response


class BodyLimitMiddleware:
    """
    Cap request bodies. FastAPI reads the whole body before a route can check who
    sent it, so without this a visitor could fill the memory or /tmp.
    """

    VISITOR_LIMIT = 64 * 1024
    USER_LIMIT = 10 * 1024 * 1024
    RESTORE_LIMIT = 101 * 1024 * 1024  # the 100 MB the restore route accepts, plus form overhead

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] in ("GET", "HEAD", "OPTIONS"):
            return await self.app(scope, receive, send)

        request = Request(scope)
        user = get_current_user(request)
        limit = self.USER_LIMIT if user else self.VISITOR_LIMIT
        if user and user["role"] == "admin" and scope["path"] == "/api/backup/restore":
            limit = self.RESTORE_LIMIT

        length = request.headers.get("content-length", "")
        if length.isdigit() and int(length) > limit:
            response = Response(
                content='{"detail":"Request is too large"}', status_code=413, media_type="application/json"
            )
            return await response(scope, receive, send)

        received = 0

        async def limited_receive():
            # Chunked requests do not say how long they are.
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > limit:
                raise HTTPException(status_code=413, detail="Request is too large")
            return message

        await self.app(scope, limited_receive, send)


class CSRFMiddleware(BaseHTTPMiddleware):
    """
    Enforce CSRF tokens for state-changing API requests that rely on cookie auth.
    """

    SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
    EXEMPT_PATHS = {
        "/api/auth/login",
        "/api/health",
        "/api/metrics",
        "/metrics",
    }

    async def dispatch(self, request: Request, call_next):
        if not request.url.path.startswith("/api"):
            return await call_next(request)

        if request.method in self.SAFE_METHODS or request.url.path in self.EXEMPT_PATHS:
            return await call_next(request)

        session_token = unsign_token(request.cookies.get("session_token"))
        if not session_token:
            return await call_next(request)

        expected = get_csrf_token_for_session(session_token)
        provided = request.headers.get("X-CSRF-Token", "")
        if not expected or not secrets.compare_digest(provided, expected):
            return Response(
                content='{"detail":"CSRF token missing or invalid"}',
                status_code=403,
                media_type="application/json",
            )

        return await call_next(request)
