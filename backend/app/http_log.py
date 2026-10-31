"""AMI-56: one `[http]` line per HTTP request.

    [http ] GET /api/sessions 200 12ms user=<id> ip=203.0.113.9
    [http ] GET /api/questions 401 3ms user=- ip=203.0.113.9 detail="invalid token: …"

The path only (a query string shows as `?…`), never headers, so no token can reach the log. The
user id comes from `request.state.user_id` (set by the auth dependency), the IP from the ASGI
scope after uvicorn's proxy headers (X-Forwarded-For from Caddy only). An error response adds
its `detail`; a 422 gives only where validation failed, not the submitted values. `/health` (the
container health check every 30 s) logs at DEBUG.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

from app.log import get_logger

log = get_logger("http")
_DETAIL_MAX = 300
_QUIET = ("/health",)


def _detail(body: bytes) -> str | None:
    try:
        data = json.loads(body)
    except ValueError:
        return None
    detail = data.get("detail") if isinstance(data, dict) else None
    if isinstance(detail, str):
        return detail[:_DETAIL_MAX]
    if isinstance(detail, list):  # FastAPI validation errors: the locations only
        locs = [".".join(str(p) for p in d.get("loc", ())) for d in detail if isinstance(d, dict)]
        return f"validation failed at {', '.join(locs)}"[:_DETAIL_MAX]
    return None


class HttpLogMiddleware:
    """Pure ASGI middleware: it sees every response, including CORS preflights and errors."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        t0 = time.perf_counter()
        status = 0
        body = bytearray()
        keep_body = False

        async def send_wrapper(message: dict[str, Any]) -> None:
            nonlocal status, keep_body
            if message["type"] == "http.response.start":
                status = int(message["status"])
                ctype = dict(message.get("headers") or []).get(b"content-type", b"")
                keep_body = status >= 400 and b"json" in ctype
            elif message["type"] == "http.response.body" and keep_body and len(body) < 4096:
                body.extend(message.get("body", b"")[: 4096 - len(body)])
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception:
            status = status or 500
            raise
        finally:
            self._log(scope, status, int((time.perf_counter() - t0) * 1000), bytes(body))

    @staticmethod
    def _log(scope: dict[str, Any], status: int, ms: int, body: bytes) -> None:
        path = scope.get("path", "")
        query = "?…" if scope.get("query_string") else ""
        client = scope.get("client")
        ip = client[0] if client else "-"
        user = (scope.get("state") or {}).get("user_id") or "-"
        method = scope.get("method", "")
        line = f"{method} {path}{query} {status} {ms}ms user={user} ip={ip}"
        if method == "OPTIONS":
            headers = dict(scope.get("headers") or [])
            origin = headers.get(b"origin", b"-").decode("latin-1")[:100]
            line += f" preflight origin={origin}"
        detail = _detail(body) if body else None
        if detail:
            line += f" detail={json.dumps(detail)}"
        level = (
            logging.DEBUG
            if path in _QUIET and status < 400
            else logging.ERROR
            if status >= 500
            else logging.INFO
        )
        log.log(level, "%s", line)
