"""Dev room: an unauthenticated interview on the sample bank/rubric, enabled by DEV_ROOM=1.

AMI-32: the name is mandatory. The page sends `{event:"hello", name}` before its `offer`; the
interview (Brain, Live) starts only once a name of 1-60 characters arrived. An `offer` first, or
no name within NAME_TIMEOUT_S, closes the socket with 4422 "name required"."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, WebSocket
from fastapi.responses import FileResponse
from starlette.websockets import WebSocketDisconnect, WebSocketState

from app.auth import valid_name
from app.brain import Brain
from app.call import Call, InactivityClock
from app.config import get_settings
from app.hooks import LogHooks
from app.live.session import LiveBridge
from app.log import get_logger
from app.models import Report, load_bank, load_rubric
from app.routes._session import run_session
from app.slots import BUSY_REASON, CLOSE_BUSY, slots

router = APIRouter()
log = get_logger("ws")
CLOSE_NAME = 4422
NAME_TIMEOUT_S = 30
BACKEND_DIR = Path(__file__).resolve().parents[2]
SAMPLES = BACKEND_DIR / "samples"
STATIC = BACKEND_DIR / "app" / "static"


class DevHooks(LogHooks):
    """Logs like LogHooks and also hands the report to the page as a dev-only `report` event."""

    def __init__(self, call: Call) -> None:
        super().__init__()
        self.call = call

    async def on_report(self, report: Report) -> None:
        await super().on_report(report)
        await self.call.to_client.put({"event": "report", "report": report.model_dump()})


def dev_content_paths() -> tuple[Path, Path]:
    """DEV_BANK / DEV_RUBRIC resolved against backend/ (default: the general-purpose set)."""
    s = get_settings()
    bank = Path(s.DEV_BANK)
    rubric = Path(s.DEV_RUBRIC)
    return (
        bank if bank.is_absolute() else BACKEND_DIR / bank,
        rubric if rubric.is_absolute() else BACKEND_DIR / rubric,
    )


@router.get("/dev")
async def dev_page() -> Any:
    return FileResponse(STATIC / "dev.html")


async def _await_name(ws: WebSocket) -> str | None:
    """Read frames until `hello` carries a valid name. Returns it, or None after closing the
    socket (4422 for an `offer` before the name or a timeout; 1000 for `end`)."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + NAME_TIMEOUT_S
    reason = "name required"
    while True:
        try:
            msg = await asyncio.wait_for(ws.receive(), max(0.0, deadline - loop.time()))
        except TimeoutError:
            reason = "name required (no hello with a name)"
            break
        except (WebSocketDisconnect, RuntimeError):
            return None
        if msg.get("type") == "websocket.disconnect":
            return None
        text = msg.get("text")
        if not text:
            continue  # mic audio before the interview starts: nothing to do with it
        try:
            ev = json.loads(text)
        except ValueError:
            continue
        kind = ev.get("event") if isinstance(ev, dict) else None
        if kind == "hello":
            name = valid_name(ev.get("name"))
            if name:
                return name
            log.warning("dev room: hello without a valid name (1-60 characters) ignored")
        elif kind == "offer":
            break
        elif kind == "end":
            if ws.client_state == WebSocketState.CONNECTED:
                await ws.close(code=1000)
            return None
    log.warning("dev room closing code=%d: %s", CLOSE_NAME, reason)
    if ws.client_state == WebSocketState.CONNECTED:
        await ws.close(code=CLOSE_NAME, reason="name required")
    return None


@router.websocket("/ws/dev")
async def dev_socket(ws: WebSocket) -> None:
    settings = get_settings()
    await ws.accept()
    name = await _await_name(ws)
    if name is None:
        return
    iid = f"dev-{uuid4().hex[:8]}"
    # AMI-58: the same process-wide cap as /ws/call, taken once the name has arrived.
    if not slots.acquire(iid):
        log.warning("dev room closing code=%d: %s", CLOSE_BUSY, BUSY_REASON)
        if ws.client_state == WebSocketState.CONNECTED:
            await ws.close(code=CLOSE_BUSY, reason=BUSY_REASON)
        return
    try:
        call = Call(
            interview_id=iid,
            user_id="dev",
            clock=InactivityClock(settings.INACTIVITY_WARN_S, settings.INACTIVITY_CANCEL_S),
        )
        log.info("interview=%s dev room connected", call.interview_id)
        bank_path, rubric_path = dev_content_paths()
        log.info("interview=%s bank=%s rubric=%s", call.interview_id, bank_path, rubric_path)
        brain = Brain(load_bank(bank_path), load_rubric(rubric_path), candidate_name=name)
        bridge = LiveBridge(call, settings)
        await run_session(ws, call, bridge, brain, DevHooks(call), announce_log=True)
    finally:
        slots.release(iid)
