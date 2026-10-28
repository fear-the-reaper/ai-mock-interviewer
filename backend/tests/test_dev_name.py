"""AMI-32 in the dev room: nothing starts until `hello` carries a name of 1-60 characters; an
`offer` before it closes the socket with 4422. Fake bridge, no Live."""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from tests.fakes.ws import FakeBridge
from tests.test_dev_room import _app


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, list[Any]]:
    """The dev app with a fake bridge; records every Brain the route creates."""
    import app.routes.dev as dev

    brains: list[Any] = []
    real_brain = dev.Brain

    def brain(*args: Any, **kw: Any) -> Any:
        b = real_brain(*args, **kw)
        brains.append(b)
        return b

    monkeypatch.setattr(dev, "LiveBridge", lambda call, settings: FakeBridge(call))
    monkeypatch.setattr(dev, "Brain", brain)
    return TestClient(_app(monkeypatch, "1")), brains


def _closed(ws: Any) -> WebSocketDisconnect:
    with pytest.raises(WebSocketDisconnect) as e:
        while True:
            ws.receive_text()
    return e.value


@pytest.mark.parametrize(
    "frames",
    [
        [{"event": "offer", "sdp": "x"}],
        [{"event": "hello", "name": "  "}, {"event": "offer", "sdp": "x"}],
        [{"event": "hello", "name": "x" * 61}, {"event": "offer", "sdp": "x"}],
        [{"event": "hello"}, {"event": "offer", "sdp": "x"}],
    ],
)
def test_offer_before_a_valid_name_closes_4422(
    started: tuple[TestClient, list[Any]], frames: list[dict[str, Any]]
) -> None:
    client, brains = started
    with client.websocket_connect("/ws/dev") as ws:
        for f in frames:
            ws.send_text(json.dumps(f))
        e = _closed(ws)
    assert e.code == 4422 and e.reason == "name required"
    assert brains == []  # no interview, no Live session


def test_end_before_a_name_closes_normally(started: tuple[TestClient, list[Any]]) -> None:
    client, brains = started
    with client.websocket_connect("/ws/dev") as ws:
        ws.send_bytes(b"\x00\x01" * 160)  # early mic audio is ignored
        ws.send_text(json.dumps({"event": "end"}))
        assert _closed(ws).code == 1000
    assert brains == []


def test_a_named_hello_starts_the_interview_with_that_name(
    started: tuple[TestClient, list[Any]],
) -> None:
    client, brains = started
    with client.websocket_connect("/ws/dev") as ws:
        ws.send_text(json.dumps({"event": "hello", "name": "  Sam Lee "}))
        assert json.loads(ws.receive_text())["event"] == "log_file"
        ws.send_text(json.dumps({"event": "end"}))
        while json.loads(ws.receive_text())["event"] != "ended":
            pass
    assert len(brains) == 1 and brains[0].profile.name == "Sam"
    assert brains[0].profile.name_source == "account"


def test_dev_page_requires_the_name(started: tuple[TestClient, list[Any]]) -> None:
    client, _ = started
    page = client.get("/dev").text
    assert '<button id="start" data-testid="start-button" disabled>' in page
    assert "Your name (required)" in page and "required" in page
    assert "n.length >= 1 && n.length <= 60" in page
    assert "e.code === 4422" in page
