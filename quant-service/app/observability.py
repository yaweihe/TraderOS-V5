from __future__ import annotations

import json
import logging
import re
import time
from contextvars import ContextVar
from uuid import uuid4

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request


request_id_context: ContextVar[str | None] = ContextVar("request_id", default=None)
task_id_context: ContextVar[str | None] = ContextVar("task_id", default=None)
_TRACE_ID = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_REQUEST_LOGGER = logging.getLogger("uvicorn.error")
logging.getLogger("uvicorn.access").disabled = True


class RequestTracingMiddleware(BaseHTTPMiddleware):
    """Attach safe correlation IDs and emit one metadata-only JSON access log."""

    def __init__(self, app, logger: logging.Logger | None = None):
        super().__init__(app)
        self.logger = logger or _REQUEST_LOGGER

    async def dispatch(self, request: Request, call_next):
        """Trace a request without logging query parameters, headers, or bodies."""
        request_id = self._safe_id(request.headers.get("x-request-id")) or str(uuid4())
        task_id = self._safe_id(request.headers.get("x-task-id"))
        request_token = request_id_context.set(request_id)
        task_token = task_id_context.set(task_id)
        started = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            response.headers["X-Request-ID"] = request_id
            if task_id:
                response.headers["X-Task-ID"] = task_id
            return response
        finally:
            self.logger.info(json.dumps({
                "event": "http_request",
                "requestId": request_id,
                "taskId": task_id,
                "method": request.method,
                "path": request.url.path,
                "statusCode": status_code,
                "durationMs": round((time.perf_counter() - started) * 1000, 2),
            }, separators=(",", ":")))
            request_id_context.reset(request_token)
            task_id_context.reset(task_token)

    @staticmethod
    def _safe_id(value: str | None) -> str | None:
        """Reject malformed or oversized external identifiers before logging them."""
        return value if value and _TRACE_ID.fullmatch(value) else None
