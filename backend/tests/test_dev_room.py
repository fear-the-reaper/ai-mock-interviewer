import json
from importlib import reload

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from tests.fakes.ws import FakeBridge


def _app(monkeypatch: pytest.MonkeyPatch, dev_room: str | None):
    if dev_room is None:
        monkeypatch.delenv("DEV_ROOM", raising=False)
    else:
        monkeypatch.setenv("DEV_ROOM", dev_room)
    get_settings.cache_clear()
    import app.main as main

    reload(main)
    return main.app


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    return TestClient(_app(monkeypatch, "1"))


def test_dev_page_served_only_when_enabled(client: TestClient) -> None:
    r = client.get("/dev")
    assert r.status_code == 200
    assert b"<script" in r.content and b"/ws/dev" in r.content


def test_app_and_dev_room_are_named_ami(client: TestClient) -> None:
    """AMI-65: the product name is AMI; the old name is gone from the API and the dev room."""
    assert client.app.title == "AMI"  # type: ignore[attr-defined]
    page = client.get("/dev").text
    assert "<h1>AMI, dev room</h1>" in page and "Mock Interviewer" not in page


def test_dev_page_absent_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    c = TestClient(_app(monkeypatch, None))
    assert c.get("/dev").status_code == 404
    assert c.get("/health").status_code == 200


def test_dev_socket_speaks_protocol_with_fake_bridge(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fake bridge: Begin → progress; end → ended ABORTED; socket closed with 1000."""
    import app.routes.dev as dev

    monkeypatch.setattr(dev, "LiveBridge", lambda call, settings: FakeBridge(call))
    with client.websocket_connect("/ws/dev") as ws:
        ws.send_text(json.dumps({"event": "hello", "name": "Sam"}))  # AMI-32: before anything
        first = json.loads(ws.receive_text())
        assert first["event"] == "log_file" and first["path"].endswith(".log")
        assert "/interviews/" in first["path"]
        second = json.loads(ws.receive_text())
        # DEV_BANK defaults to general-bank-v2 (AMI-30): four bank questions after the intro.
        assert second == {"event": "progress", "position": 0, "total": 4}
        ws.send_bytes(b"\x00\x01" * 160)  # mic audio is accepted before anything else
        ws.send_text(json.dumps({"event": "end"}))
        msgs = []
        while True:
            m = ws.receive()
            if m.get("text"):
                msgs.append(json.loads(m["text"]))
                if msgs[-1]["event"] == "ended":
                    break
        assert msgs[-1]["status"] == "ABORTED"
        # Manager task E: `ended` goes out at once; the timings block follows it.
        after = json.loads(ws.receive_text())
        assert after["event"] == "timings" and after["status"] == "ABORTED"
        assert {"event": "stage", "stage": "intro"} in msgs


def test_dev_socket_answers_sdp_offer_and_switches_to_rtc(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AMI-23: an `offer` gets an `answer` with an audio m-line; audio then travels over WebRTC."""
    import asyncio

    from aiortc import RTCPeerConnection

    import app.routes.dev as dev

    monkeypatch.setattr(dev, "LiveBridge", lambda call, settings: FakeBridge(call))

    async def make_offer() -> str:
        pc = RTCPeerConnection()
        pc.addTransceiver("audio", direction="sendrecv")
        offer = await pc.createOffer()
        await pc.setLocalDescription(offer)
        sdp = pc.localDescription.sdp
        await pc.close()
        return sdp

    offer_sdp = asyncio.run(make_offer())
    with client.websocket_connect("/ws/dev") as ws:
        ws.send_text(json.dumps({"event": "hello", "name": "Sam"}))
        ws.send_text(json.dumps({"event": "offer", "sdp": offer_sdp}))
        answer = None
        for _ in range(10):
            m = json.loads(ws.receive_text())
            if m["event"] == "answer":
                answer = m
                break
        assert answer is not None and "m=audio" in answer["sdp"]
        ws.send_text(json.dumps({"event": "playback_done"}))  # ignored over WebRTC
        ws.send_bytes(b"\x00\x01" * 160)  # ignored over WebRTC (one warning)
        ws.send_text(json.dumps({"event": "end"}))
        while True:
            m = ws.receive()
            if m.get("text") and json.loads(m["text"])["event"] == "ended":
                break
