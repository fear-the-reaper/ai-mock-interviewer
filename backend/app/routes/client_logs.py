"""AMI-56: `POST /api/client-logs`, the browser's verbose log (contract: IMPLEMENTATION_PLAN.md).

The token is optional (header, or the body's `token` for `navigator.sendBeacon`): without a
valid one the call is anonymous with stricter limits, never a 401, so a page that can't sign in
can still say why. Lines for the caller's own session go beside that interview's log; the rest
go to a daily file. Answers 204.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse

from app import clientlog
from app.auth import AuthError, verify_jwt_async
from app.config import get_settings
from app.db import Db, get_db
from app.interview_log import find_stem, log_dir, new_stem

router = APIRouter(prefix="/api")
log = clientlog.log
DbDep = Depends(get_db)
_write_lock = asyncio.Lock()


def _error(status: int, detail: str, **headers: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"detail": detail}, headers=headers or None)


async def _user(request: Request, body_token: Any) -> str | None:
    """The verified user id, or None (anonymous). The token is never logged."""
    header = request.headers.get("authorization") or ""
    token = header[7:].strip() if header[:7].lower() == "bearer " else ""
    if not token and isinstance(body_token, str):
        token = body_token.strip()
    if not token:
        return None
    s = get_settings()
    try:
        claims = await verify_jwt_async(
            token, s.SUPABASE_JWT_SECRET, s.supabase_jwks_url or None, leeway=s.JWT_LEEWAY_S
        )
    except AuthError as e:
        log.info("client log: token rejected (%s): stored as anonymous", e)
        return None
    request.state.user_id = str(claims["sub"])  # for the [http] line
    return str(claims["sub"])


async def _target(db: Db, user: str | None, session_id: Any) -> tuple[Any, str]:
    """(file path, kind): the caller's own session's client log, else the daily file."""
    root = log_dir()
    sid = None
    if isinstance(session_id, str) and session_id:
        try:
            sid = str(uuid.UUID(session_id))
        except ValueError:
            sid = None
    if user is not None and sid is not None:
        try:
            row = await db.get_session(sid)
        except Exception as e:  # noqa: BLE001  the database is down: keep the lines anyway
            log.warning("client log: session lookup failed (%s): daily file", type(e).__name__)
            row = None
        if row is not None and str(row.get("user_id")) == user:
            interviews = root / "interviews"
            stem = find_stem(interviews, sid) or new_stem(sid)
            return interviews / f"{stem}.client.log", "session"
    return clientlog.daily_path(root, user), "daily"


@router.post("/client-logs", status_code=204, response_class=Response)
async def client_logs(request: Request, db: Db = DbDep) -> Response:
    """Store one flush of the browser's log; see the module docstring."""
    raw = bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw) > clientlog.MAX_BYTES:
            return _error(413, "client log body over 128 KB")
    try:
        body = json.loads(raw)
    except ValueError:
        return _error(422, "body is not JSON")
    if not isinstance(body, dict):
        return _error(422, "body must be an object")
    user = await _user(request, body.get("token"))
    ip = request.client.host if request.client else "-"
    max_bytes, max_lines, per_minute = (
        (clientlog.MAX_BYTES, clientlog.MAX_LINES, clientlog.PER_MINUTE)
        if user
        else (clientlog.ANON_MAX_BYTES, clientlog.ANON_MAX_LINES, clientlog.ANON_PER_MINUTE)
    )
    if len(raw) > max_bytes:
        return _error(413, f"client log body over {max_bytes // 1024} KB")
    wait = clientlog.limiter.allow(f"user:{user}" if user else f"ip:{ip}", per_minute)
    if wait is not None:
        log.info("client log rate limited: %s", f"user={user}" if user else f"ip={ip}")
        return _error(429, "too many client log requests", **{"Retry-After": str(int(wait))})
    page_id = clientlog.valid_page_id(body.get("page_id"))
    route = body.get("route")
    lines = body.get("lines")
    if page_id is None:
        return _error(422, "page_id must be 1-64 of [A-Za-z0-9_-]")
    if not isinstance(route, str) or not route:
        return _error(422, "route is required")
    if not isinstance(lines, list) or not lines:
        return _error(422, "lines must be a non-empty list")
    if len(lines) > max_lines:
        return _error(413, f"at most {max_lines} lines per request")
    path, kind = await _target(db, user, body.get("session_id"))
    ua = clientlog.clean(request.headers.get("user-agent") or "-", clientlog.UA_MAX)
    header = (
        f"--- page={page_id} route={clientlog.clean(route.split('?', 1)[0], clientlog.ROUTE_MAX)}"
        f" user={user or 'anon'} ip={ip} ua={ua} lines={len(lines)}\n"
    ).replace("\n    | ", " ")
    formatted = [clientlog.format_line(item) for item in lines]
    async with _write_lock:
        written = await asyncio.to_thread(clientlog.append, path, header, formatted)
    log.info(
        "client log: user=%s page=%s lines=%d/%d → %s (%s)",
        user or "anon",
        page_id,
        written,
        len(lines),
        path.name,
        kind,
    )
    return Response(status_code=204)
