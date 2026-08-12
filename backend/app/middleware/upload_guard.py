from __future__ import annotations

from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from fastapi.responses import JSONResponse

from app.services.upload_guard import MAX_MB, check_upload


class UploadGuardMiddleware:
    """Raw ASGI middleware that validates multipart uploads without consuming the body.

    Buffers the request body, parses it with Starlette's multipart parser to run
    ``check_upload`` on each file field, then replays the body for the downstream
    handler.  This avoids the ``BaseHTTPMiddleware`` pitfall where calling
    ``request.form()`` exhausts the receive stream.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        method = scope.get("method", "")
        headers = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope.get("headers", [])}
        content_type = headers.get("content-type", "")

        if method != "POST" or "multipart/form-data" not in content_type:
            await self.app(scope, receive, send)
            return

        content_length = headers.get("content-length")
        if content_length and int(content_length) > MAX_MB * 1024 * 1024:
            resp = JSONResponse(status_code=413, content={"detail": f"文件超过 {MAX_MB}MB 限制"})
            await resp(scope, receive, send)
            return

        # ---- buffer the entire request body -----------------------------------------------
        body_chunks: list[bytes] = []
        more_body = True
        while more_body:
            message = await receive()
            body_chunks.append(message.get("body", b""))
            more_body = message.get("more_body", False)
        body = b"".join(body_chunks)

        # ---- validate each file via Starlette's own multipart parser -----------------------
        body_sent = False

        async def _body_receive() -> Message:
            nonlocal body_sent
            if not body_sent:
                body_sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            return {"type": "http.disconnect"}

        request = Request(scope, _body_receive)
        try:
            form = await request.form()
        except Exception:
            form = None  # malformed — let the real handler deal with it

        if form is not None:
            for field in form.values():
                if hasattr(field, "filename"):
                    result = await check_upload(field)
                    if not result.ok:
                        resp = JSONResponse(status_code=422, content={"detail": result.reason})
                        await resp(scope, receive, send)
                        return

        # ---- replay the body for the downstream handler ------------------------------------
        sent = False

        async def _receive() -> Message:
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            return {"type": "http.disconnect"}

        await self.app(scope, _receive, send)
