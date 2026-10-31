"""AMI-56: verbose `[ws]` and `[rtc]` lines, and the `client` block of summary.json. The WebRTC
flow is real aiortc on this machine (host candidates only, no STUN); no cloud or model calls."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import pytest
from aiortc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription
from aiortc.mediastreams import AudioStreamTrack
from fastapi.testclient import TestClient

from app import rtc as rtc_mod
from app.call import Call, ConnInfo, InactivityClock
from app.config import get_settings
from app.interview_log import log_dir
from tests.test_client_logs import body
from tests.test_ws_call import client, db, interview_id, token  # noqa: F401  (fixtures)

UA = "Mozilla/5.0 (test) Firefox/159"
ORIGIN = "http://localhost:5173"


def _msgs(caplog: pytest.LogCaptureFixture, logger: str) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == logger]


# ---- [ws] and summary.json `client` -----------------------------------------------------------


def test_ws_lines_and_the_summary_client_block(
    client: TestClient,  # noqa: F811
    interview_id: str,  # noqa: F811
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG, logger="app.ws")
    # The page's client log arrives before the socket: the server log reuses its stem.
    auth = {"Authorization": f"Bearer {token()}"}
    client.post("/api/client-logs", json=body(session_id=interview_id), headers=auth)
    headers = {"origin": ORIGIN, "user-agent": UA}
    with client.websocket_connect("/ws/call", headers=headers) as ws:
        ws.send_text(json.dumps({"event": "auth", "session_id": interview_id, "token": token()}))
        assert json.loads(ws.receive_text())["event"] == "progress"
        for _ in range(2):
            ws.send_text(json.dumps({"event": "ping"}))
        ws.send_text(json.dumps({"event": "end"}))
        while json.loads(ws.receive_text())["event"] != "ended":
            pass
    msgs = _msgs(caplog, "app.ws")
    assert f"ws/call connect attempt ip=testclient origin={ORIGIN} ua={UA!r}" in msgs
    assert any(m.startswith("ws/call accepted in ") and "(ip=testclient)" in m for m in msgs)
    assert any(
        f"session={interview_id} authenticated user=user-1 client=testclient in " in m for m in msgs
    )
    closed = next(m for m in msgs if "session closed status=" in m)
    assert f"interview={interview_id} session closed status=ABORTED by " in closed
    assert closed.endswith("pings=2")
    [summary_file] = (log_dir() / "interviews").glob(f"*_{interview_id}.summary.json")
    c = json.loads(summary_file.read_text())["client"]
    stem = summary_file.name.removesuffix(".summary.json")
    assert c["user_agent"] == UA and c["origin"] == ORIGIN
    assert c["log_file"] == f"{stem}.client.log" and c["log_file_present"] is True
    assert c["ws"]["pings"] == 2 and c["ws"]["accept_ms"] >= 0 and c["ws"]["auth_ms"] >= 0
    assert c["rtc"]["offer_ms"] is None  # no WebRTC in this session (fake bridge, no offer)


def test_ws_auth_failures_and_early_closes_say_why_and_when(
    client: TestClient,  # noqa: F811
    interview_id: str,  # noqa: F811
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="app.ws")
    with client.websocket_connect("/ws/call") as ws:
        ws.send_text(json.dumps({"event": "auth", "session_id": interview_id, "token": "nope"}))
        with pytest.raises(Exception):  # noqa: B017  closed by the server
            ws.receive_text()
    with client.websocket_connect("/ws/call") as ws:
        ws.close(code=1001)
    msgs = _msgs(caplog, "app.ws")
    assert any(
        m.startswith("ws/call closing code=4401 after ") and "invalid token" in m for m in msgs
    )
    assert any(m.startswith("ws/call closed by the client before auth: code=1001") for m in msgs)
    assert all("nope" not in m for m in msgs)


def test_conn_info_summary_shape() -> None:
    c = ConnInfo(user_agent="ua", accept_ms=1, auth_ms=2, pings=3)
    s = c.summary("x.client.log", False)
    assert s["log_file"] == "x.client.log" and s["log_file_present"] is False
    assert set(s["ws"]) == {"accept_ms", "auth_ms", "pings"}
    assert set(s["rtc"]) == {
        "offer_ms",
        "answer_ms",
        "ice_connected_ms",
        "connected_ms",
        "first_audio_in_ms",
        "first_audio_out_ms",
        "selected_pair",
        "local_candidates",
        "remote_candidates",
    }


# ---- [rtc]: a real local WebRTC call ----------------------------------------------------------


async def test_rtc_lines_through_a_real_local_connection(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="app.rtc")
    monkeypatch.delenv("ICE_SERVERS", raising=False)
    get_settings.cache_clear()
    call = Call("i-rtc", "u1", InactivityClock(60, 120))
    browser = RTCPeerConnection(RTCConfiguration(iceServers=[]))
    browser.addTrack(AudioStreamTrack())  # the candidate's mic: silence frames
    received: list[Any] = []

    @browser.on("track")
    def on_track(track: Any) -> None:
        async def drain() -> None:
            while True:
                received.append(await track.recv())

        asyncio.ensure_future(drain())

    peer = rtc_mod.RtcPeer(call)
    try:
        await browser.setLocalDescription(await browser.createOffer())
        answer = await peer.answer(browser.localDescription.sdp)
        await browser.setRemoteDescription(RTCSessionDescription(sdp=answer, type="answer"))
        call.audio_out.put_nowait(b"\x01\x00" * 4800)  # 0.2 s of interviewer audio
        for _ in range(200):
            c = call.conn
            if (
                c.connected_ms is not None
                and c.first_audio_in_ms is not None
                and (c.first_audio_out_ms is not None)
            ):
                break
            await asyncio.sleep(0.05)
        await asyncio.sleep(0.1)
    finally:
        await peer.close()
        await browser.close()
    c = call.conn
    assert c.offer_ms is not None and c.answer_ms is not None and c.answer_ms >= 0
    assert c.ice_connected_ms is not None and c.connected_ms is not None
    assert c.first_audio_in_ms is not None and c.first_audio_out_ms is not None
    assert c.local_candidates.get("host", 0) >= 1 and c.remote_candidates.get("host", 0) >= 1
    assert c.selected_pair == "host/udp → host/udp"
    msgs = _msgs(caplog, "app.rtc")
    for needle in (
        "offer received ",
        "answered offer in ",
        "local ICE candidates host=",
        "ICE gathering complete",
        "ICE connection checking",
        "peer connection connected",
        "selected ICE pair host/udp → host/udp",
        "DTLS connected",
        "first mic audio frame received",
        "first interviewer audio frame sent",
    ):
        assert any(needle in m for m in msgs), needle
    rtc_lines = [m for m in msgs if not m.startswith(("flush:", "playback_done"))]
    assert all("interview=i-rtc" in m for m in rtc_lines), rtc_lines
    assert all("a=candidate" not in m and "v=0" not in m for m in msgs)  # no SDP in the log


class FakePeer:
    """Records the handlers RtcPeer registers so a state flow can be played by hand."""

    def __init__(self, configuration: Any = None) -> None:
        self.handlers: dict[str, Any] = {}
        self.connectionState = "new"
        self.iceConnectionState = "new"
        self.iceGatheringState = "new"
        self.signalingState = "stable"

    def addTrack(self, track: Any) -> None: ...

    def getTransceivers(self) -> list[Any]:
        return []  # no internals: the selected pair is "unknown"

    def on(self, event: str) -> Any:
        def register(f: Any) -> Any:
            self.handlers[event] = f
            return f

        return register


async def test_rtc_failure_states_are_warnings(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="app.rtc")
    monkeypatch.setattr(rtc_mod, "RTCPeerConnection", FakePeer)
    call = Call("i-fake", "u1", InactivityClock(60, 120))
    peer = rtc_mod.RtcPeer(call)
    pc: FakePeer = peer.pc  # type: ignore[assignment]
    call.conn.offer_at = call.conn.t0
    for attr, event, state in (
        ("signalingState", "signalingstatechange", "have-remote-offer"),
        ("iceGatheringState", "icegatheringstatechange", "gathering"),
        ("iceConnectionState", "iceconnectionstatechange", "checking"),
        ("connectionState", "connectionstatechange", "connecting"),
        ("connectionState", "connectionstatechange", "connected"),
        ("iceConnectionState", "iceconnectionstatechange", "failed"),
        ("connectionState", "connectionstatechange", "failed"),
    ):
        setattr(pc, attr, state)
        result = pc.handlers[event]()
        if asyncio.iscoroutine(result):
            await result
    recs = [r for r in caplog.records if r.name == "app.rtc"]
    text = [r.getMessage() for r in recs]
    assert "interview=i-fake signaling have-remote-offer" in text
    assert any(m.startswith("interview=i-fake ICE gathering gathering (") for m in text)
    assert "interview=i-fake selected ICE pair: unknown" in text
    warnings = [r.getMessage() for r in recs if r.levelno == logging.WARNING]
    assert any("ICE connection failed" in m for m in warnings)
    assert any("peer connection failed" in m for m in warnings)
    assert call.conn.connected_ms is not None and call.conn.selected_pair is None
