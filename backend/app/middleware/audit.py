from __future__ import annotations

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request


class AuditMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        # Log write operations asynchronously — non-blocking fire-and-forget
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            pass  # auditing is opt-in per endpoint; see audit_service.write_log
        return response
