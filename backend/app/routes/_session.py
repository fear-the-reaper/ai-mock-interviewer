"""One interview over one WebSocket: reader, writer, Live bridge and the Brain loop in a TaskGroup.

`/ws/dev` (AMI-22) calls this directly; `/ws/call` (AMI-11) calls it after JWT auth with DbHooks.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from typing import Any

from fastapi import WebSocket
from starlette.websockets import WebSocketDisconnect, WebSocketState

from app.auth import valid_name
from app.brain import BridgeLike, InterviewLoop
from app.call import END_OF_ANSWER, Call, ClientEnd, PlaybackDone, SocketClosed
from app.hooks import Hooks
from app.interview_log import interview_log
from app.log import get_logger
from app.rtc import RtcPeer

log = get_logger("ws")


async def run_session(
    ws: WebSocket,
    call: Call,
    bridge: BridgeLike,
    brain: Any,
    hooks: Hooks,
    *,
    announce_log: bool = False,
) -> str:
    """Run until the loop ends, flush `to_client` (so `ended` reaches the browser), close 1000.

    Everything runs inside `interview_log()`, so every task's records go to this interview's
    file. `announce_log` (dev room) tells the page where that file is.
    """
    loop = InterviewLoop(call, bridge, brain, hooks=hooks)
    status = "FAILED"
    peer: dict[str, RtcPeer] = {}  # filled by the reader on the client's `offer` (AMI-23)
    with interview_log(call.interview_id) as ilog:
        if announce_log and ilog is not None:
            await call.to_client.put({"event": "log_file", "path": str(ilog.path)})
        try:
            async with asyncio.TaskGroup() as tg:
                reader = tg.create_task(_reader(ws, call, peer, brain), name="ws-reader")
                writer = tg.create_task(_writer(ws, call), name="ws-writer")
                bridge_t = tg.create_task(bridge.run(), name="live-bridge")  # type: ignore[attr-defined]
                loop_t = tg.create_task(loop.run(), name="brain-loop")
                status = await loop_t
                await call.to_client.join()
                for t in (reader, writer, bridge_t):
                    t.cancel()
        finally:
            if (rtc := peer.get("pc")) is not None:
                with contextlib.suppress(Exception):
                    await rtc.close()
    closed_by = "the client"
    if ws.client_state == WebSocketState.CONNECTED:
        closed_by = "the server (code=1000)"
        with contextlib.suppress(Exception):
            await ws.close(code=1000)
    log.info(
        "interview=%s session closed status=%s by %s after %dms pings=%d",
        call.interview_id,
        status,
        closed_by,
        call.conn.since_connect(),
        call.conn.pings,
    )
    return status


async def _reader(
    ws: WebSocket, call: Call, peer: dict[str, RtcPeer] | None = None, brain: Any = None
) -> None:
    audio_chunks = 0
    ignored_binary_warned = False
    peer = {} if peer is None else peer
    while True:
        try:
            msg = await ws.receive()
        except WebSocketDisconnect:
            msg = {"type": "websocket.disconnect"}
        if msg["type"] == "websocket.disconnect":
            log.info(
                "interview=%s socket closed by client code=%s reason=%r after %dms "
                "(audio_chunks=%d pings=%d)",
                call.interview_id,
                msg.get("code", "-"),
                msg.get("reason") or "",
                call.conn.since_connect(),
                audio_chunks,
                call.conn.pings,
            )
            await call.inbox.put(SocketClosed())
            return
        if msg.get("bytes") is not None:
            audio_chunks += 1
            data = msg["bytes"]
            if call.audio_transport == "rtc":
                if not ignored_binary_warned:
                    ignored_binary_warned = True
                    log.warning(
                        "interview=%s binary frame ignored: audio travels over WebRTC",
                        call.interview_id,
                    )
                continue
            log.debug(
                "interview=%s mic frame %d bytes state=%s", call.interview_id, len(data), call.state
            )
            if line := call.mic_received(len(data)):
                log.info("interview=%s %s", call.interview_id, line)
            await call.to_live.put(data)
            continue
        text = msg.get("text")
        if not text:
            continue
        try:
            ev = json.loads(text)
        except ValueError:
            log.warning("interview=%s bad JSON frame ignored", call.interview_id)
            continue
        kind = ev.get("event")
        if kind == "ping":
            # AMI-55: the client's keep-alive every 25 s (Cloudflare closes a WebSocket idle for
            # 100 s). Nothing to do and no reply; debug only, so it doesn't flood the log. AMI-56:
            # counted for the close line and the summary.
            call.conn.pings += 1
            log.debug("interview=%s ← ping (%d)", call.interview_id, call.conn.pings)
            continue
        log.info("interview=%s ← %s", call.interview_id, kind)
        if kind == "offer":
            if "pc" in peer:
                log.warning("interview=%s second offer ignored", call.interview_id)
                continue
            rtc = peer["pc"] = RtcPeer(call)
            try:
                sdp = await rtc.answer(str(ev.get("sdp", "")))
            except Exception as e:  # noqa: BLE001  bad SDP: tell the page, keep the session
                log.error("interview=%s offer rejected: %r", call.interview_id, e)
                del peer["pc"]
                await call.to_client.put({"event": "error", "detail": f"offer rejected: {e}"})
                continue
            await call.to_client.put({"event": "answer", "sdp": sdp})
        elif kind == "ice":
            existing = peer.get("pc")
            if existing is None:
                log.warning("interview=%s ice before offer ignored", call.interview_id)
                continue
            try:
                await existing.add_ice(ev.get("candidate") or {})
            except Exception as e:  # noqa: BLE001
                log.warning("interview=%s bad ice candidate ignored: %r", call.interview_id, e)
        elif kind == "playback_done":
            if call.audio_transport == "rtc":
                log.debug(
                    "interview=%s client playback_done ignored: derived server-side over WebRTC",
                    call.interview_id,
                )
            else:
                await call.inbox.put(PlaybackDone())
        elif kind == "end":
            await call.inbox.put(ClientEnd())
        elif kind == "done_answering":
            # AMI-40: end the candidate's turn now. Only while it is their turn: a press while
            # the interviewer speaks or thinks has nothing to end.
            if call.state == "listening":
                log.info(
                    "interview=%s done_answering: ending the candidate's turn", call.interview_id
                )
                await call.to_live.put(END_OF_ANSWER)
            else:
                log.info(
                    "interview=%s done_answering ignored: interviewer is %s",
                    call.interview_id,
                    call.state,
                )
        elif kind == "hello":
            # Dev room: the candidate's name from the page's field (the real app takes it from
            # the account token). Never from a transcript: Live mishears names.
            name = valid_name(ev.get("name"))  # AMI-32: 1-60 characters after trimming
            setter = getattr(brain, "set_candidate_name", None)
            if name and setter is not None:
                setter(name)
        elif kind == "auth":
            pass  # already handled by the route (or not required in the dev room)
        else:
            log.warning("interview=%s unknown client event %r", call.interview_id, kind)


async def _writer(ws: WebSocket, call: Call) -> None:
    while True:
        item = await call.to_client.get()
        try:
            if isinstance(item, bytes):
                await ws.send_bytes(item)
            else:
                if item.get("event") in ("report", "timings", "answer"):
                    log.info("interview=%s → {'event': %r}", call.interview_id, item["event"])
                else:
                    log.info("interview=%s → %s", call.interview_id, item)
                await ws.send_text(json.dumps(item))
        except Exception as e:  # noqa: BLE001  socket gone: drop, keep draining so join() returns
            log.debug("interview=%s send failed: %r", call.interview_id, e)
        finally:
            call.to_client.task_done()
