"""`/ws/call`: the browser's single connection for a real interview (AMI-11).

First frame must be `{event:"auth", session_id, token}` (AMI-37; `interview_id` is accepted as
an alias for one release). The Supabase JWT is verified, the session row must belong to that
user and be IN_PROGRESS; then the same `run_session` as the dev room runs the bridge and the
Brain loop, built from the session's interview snapshot, with DbHooks persisting the three write
points.

Close codes: 4401 any auth failure, 4409 interview not IN_PROGRESS, 4422 the account has no
name (AMI-32: the name is mandatory; nothing is started), 4429 "interviewer busy" (AMI-58: the
MAX_CONCURRENT_INTERVIEWS cap is reached; nothing is started and the session stays IN_PROGRESS,
so the same session_id can reconnect later), 1011 unexpected error, 1000 normal end (sent by
run_session).
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Depends, WebSocket
from starlette.websockets import WebSocketDisconnect, WebSocketState

from app.auth import AuthError, account_name, greeting_name, verify_jwt_async
from app.brain import Brain, BridgeLike
from app.call import Call, InactivityClock
from app.config import Settings, get_settings
from app.db import Db, get_db
from app.hooks import DbHooks
from app.interview_model import bank_from_snapshot, is_legacy_snapshot
from app.live.session import LiveBridge
from app.log import get_logger
from app.models import Rubric
from app.progress import MAX_EARLIER_SESSIONS, previous_attempt
from app.routes._session import run_session
from app.slots import BUSY_REASON, CLOSE_BUSY, slots

router = APIRouter()
log = get_logger("ws")

CLOSE_AUTH, CLOSE_STATE, CLOSE_NAME, CLOSE_ERROR = 4401, 4409, 4422, 1011
AUTH_TIMEOUT_S = 10

BridgeFactory = Callable[[Call, Settings], BridgeLike]
DbDep = Depends(get_db)


def get_bridge_factory() -> BridgeFactory:
    """Dependency so tests can swap the Live bridge for a fake."""
    return lambda call, settings: LiveBridge(call, settings)


BridgeDep = Depends(get_bridge_factory)


def _ms(t0: float) -> int:
    return int((time.monotonic() - t0) * 1000)


async def _close(ws: WebSocket, code: int, reason: str, t0: float | None = None) -> None:
    after = f" after {_ms(t0)}ms" if t0 is not None else ""
    log.warning("ws/call closing code=%d%s: %s", code, after, reason)
    if ws.client_state == WebSocketState.CONNECTED:
        await ws.close(code=code, reason=reason[:120])


async def _authenticate(
    ws: WebSocket, settings: Settings, db: Db, t0: float | None = None
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """Read the auth frame; return (session row, token claims), or close and return None."""
    try:
        raw = await asyncio.wait_for(ws.receive_text(), AUTH_TIMEOUT_S)
    except TimeoutError:
        await _close(ws, CLOSE_AUTH, "auth frame not received in time", t0)
        return None
    except WebSocketDisconnect as e:
        log.warning(
            "ws/call closed by the client before auth: code=%s reason=%r after %sms",
            e.code,
            e.reason or "",
            _ms(t0) if t0 is not None else "-",
        )
        return None
    except RuntimeError:
        return None
    try:
        frame = json.loads(raw)
    except ValueError:
        await _close(ws, CLOSE_AUTH, "first frame is not JSON", t0)
        return None
    if not isinstance(frame, dict) or frame.get("event") != "auth":
        await _close(ws, CLOSE_AUTH, "first frame must be auth", t0)
        return None
    session_id = str(frame.get("session_id") or frame.get("interview_id") or "")
    token = str(frame.get("token") or "")
    try:
        claims = await verify_jwt_async(
            token,
            settings.SUPABASE_JWT_SECRET,
            settings.supabase_jwks_url or None,
            leeway=settings.JWT_LEEWAY_S,
        )
    except AuthError as e:
        await _close(ws, CLOSE_AUTH, f"invalid token: {e}", t0)
        return None
    row = await db.get_session(session_id) if session_id else None
    if row is None or str(row.get("user_id")) != str(claims["sub"]):
        await _close(ws, CLOSE_AUTH, "session not found for this user", t0)
        return None
    if row.get("status") != "IN_PROGRESS":
        await _close(ws, CLOSE_STATE, f"session is {row.get('status')}", t0)
        return None
    return row, claims


async def _history(
    db: Db, user_id: str, interview_id: Any, session_id: str
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """AMI-41/45: (the completed attempts at this interview, oldest first, for the deltas; every
    earlier completed session of the user across all interviews, newest first, capped at
    MAX_EARLIER_SESSIONS). The current session is IN_PROGRESS, so it is in neither."""
    same_rows = (
        await db.completed_sessions(user_id, int(interview_id)) if interview_id is not None else []
    )
    recent = await db.recent_completed_sessions(user_id, limit=MAX_EARLIER_SESSIONS + 1)
    recent = [r for r in recent if str(r["id"]) != session_id]
    if len(recent) > MAX_EARLIER_SESSIONS:
        log.warning(
            "interview=%s history capped: more than %d earlier completed sessions, the newest %d "
            "go into the analysis",
            interview_id,
            MAX_EARLIER_SESSIONS,
            MAX_EARLIER_SESSIONS,
        )
        recent = recent[:MAX_EARLIER_SESSIONS]
    reports = await db.reports_for([str(r["id"]) for r in [*same_rows, *recent]])
    same = [previous_attempt(r, reports.get(str(r["id"]))) for r in same_rows]
    earlier = [previous_attempt(r, reports.get(str(r["id"]))) for r in recent]
    log.info(
        "interview=%s history: same-interview completed=%d earlier sessions=%d",
        interview_id,
        len(same),
        len(earlier),
    )
    return same, earlier


@router.websocket("/ws/call")
async def call_socket(
    ws: WebSocket,
    db: Db = DbDep,
    make_bridge: BridgeFactory = BridgeDep,
) -> None:
    settings = get_settings()
    t0 = time.monotonic()
    # AMI-56: every attempt. The client's address as uvicorn resolved it: X-Forwarded-For is
    # trusted only from Caddy on 127.0.0.1 (deploy/Dockerfile), so this is the browser's side.
    peer = ws.client.host if ws.client else "-"
    origin = (ws.headers.get("origin") or "-")[:200]
    agent = (ws.headers.get("user-agent") or "-")[:300]
    log.info("ws/call connect attempt ip=%s origin=%s ua=%r", peer, origin, agent)
    await ws.accept()
    accept_ms = _ms(t0)
    log.info("ws/call accepted in %dms (ip=%s); waiting for the auth frame", accept_ms, peer)
    auth = await _authenticate(ws, settings, db, t0)
    if auth is None:
        return
    session, claims = auth
    name = account_name(claims)
    if name is None:
        await _close(ws, CLOSE_NAME, "name required", t0)
        return
    # AMI-58: every check has passed; take a slot or refuse before anything starts (no Brain, no
    # Live session, no interview log; the session row stays IN_PROGRESS for a later reconnect).
    sid = str(session["id"])
    if not slots.acquire(sid):
        await _close(ws, CLOSE_BUSY, BUSY_REASON, t0)
        return
    try:
        call = Call(
            interview_id=sid,  # the session id (the loop's historic name)
            user_id=str(session["user_id"]),
            clock=InactivityClock(settings.INACTIVITY_WARN_S, settings.INACTIVITY_CANCEL_S),
        )
        snapshot = session["interview_snapshot"]
        call.persona = str((snapshot or {}).get("interviewer_persona") or "")
        call.conn.t0, call.conn.ip, call.conn.origin, call.conn.user_agent = t0, peer, origin, agent
        call.conn.accept_ms, call.conn.auth_ms = accept_ms, _ms(t0)
        log.info(
            "session=%s authenticated user=%s client=%s in %dms",
            call.interview_id,
            call.user_id,
            peer,
            call.conn.auth_ms,
        )
        previous, earlier = await _history(
            db, call.user_id, session.get("interview_id"), call.interview_id
        )
        brain = Brain(
            bank_from_snapshot(
                snapshot, opening=session.get("opening"), closing=session.get("closing")
            ),
            Rubric.model_validate(session["rubric_snapshot"]),
            candidate_name=name,
            candidate_first_name=greeting_name(claims),  # AMI-36: by first name
            # AMI-37: no intro stage; the spoken feedback stays (legacy bank snapshots as before)
            feedback_stage=None if is_legacy_snapshot(snapshot) else True,
            previous_attempts=previous,  # AMI-41: progress across attempts
            earlier_sessions=earlier,  # AMI-45: every earlier session, and the improvement track
        )
        brain.interview_id = session.get("interview_id")
        bridge = make_bridge(call, settings)
        await run_session(ws, call, bridge, brain, DbHooks(db))
    except Exception:  # noqa: BLE001  unexpected: the loop/bridge already logged details
        log.exception("interview=%s session failed", sid)
        await _close(ws, CLOSE_ERROR, "internal error", t0)
    finally:
        slots.release(sid)  # every exit: normal end, abort, cancel, disconnect, crash
