from __future__ import annotations

import hmac

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse


class InternalServiceAuthMiddleware(BaseHTTPMiddleware):
    """Require a shared service credential for internal APIs when configured."""

    def __init__(self, app, token: str = ""):
        super().__init__(app)
        self.token = token.strip()
        if self.token and len(self.token) < 32:
            raise ValueError("INTERNAL_SERVICE_TOKEN must contain at least 32 characters")

    async def dispatch(self, request: Request, call_next):
        """Reject missing or invalid credentials without exposing comparison details."""
        if not self.token or not request.url.path.startswith("/internal/v1/"):
            return await call_next(request)
        supplied = request.headers.get("x-internal-service-token", "")
        if not hmac.compare_digest(supplied, self.token):
            return JSONResponse(
                status_code=401,
                content={"detail": {"code": "INVALID_SERVICE_CREDENTIAL"}},
            )
        return await call_next(request)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Apply browser-safe response headers even to rejected internal requests."""

    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
        return response
