"""AMI-58: MAX_CONCURRENT_INTERVIEWS. At the cap a socket is closed 4429 "interviewer busy" before
anything starts, the session row stays IN_PROGRESS for a later reconnect, and a slot is released
on every exit path. Fake Supabase and fake bridges; no model or Live calls."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import app.routes.call as call_route
import app.routes.dev as dev_route
from app.config import get_settings
from app.db import Db
from app.interview_log import log_dir
from app.slots import InterviewSlots, slots
from tests.fakes.ws import FakeBridge
from tests.test_ws_call import client, db, token  # noqa: F401  (fixtures)
from tests.v3_seed import RUBRIC, snapshot


@pytest.fixture(autouse=True)
def _cap(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("MAX_CONCURRENT_INTERVIEWS", "1")
    get_settings.cache_clear()
    slots.in_use = 0
    yield
    slots.in_use = 0


def new_session(db: Db, user: str = "user-1") -> str:  # noqa: F811
    return str(asyncio.run(db.insert_session(user, None, snapshot(), RUBRIC))["id"])


def auth(ws: Any, sid: str, user: str = "user-1") -> None:
    ws.send_text(json.dumps({"event": "auth", "session_id": sid, "token": token(user)}))


def started(ws: Any) -> bool:
    """True when the interview started (first frame `progress`); False on a 4429 close."""
    try:
        return json.loads(ws.receive_text())["event"] == "progress"
    except WebSocketDisconnect as e:
        assert (e.code, e.reason) == (4429, "interviewer busy")
        return False


def finish(ws: Any) -> None:
    ws.send_text(json.dumps({"event": "end"}))
    while json.loads(ws.receive_text())["event"] != "ended":
        pass


def status(db: Db, sid: str) -> str:  # noqa: F811
    row = asyncio.run(db.get_session(sid))
    assert row is not None
    return str(row["status"])


def test_a_normal_end_releases_the_slot(client: TestClient, db: Db) -> None:  # noqa: F811
    sid = new_session(db)
    with client.websocket_connect("/ws/call") as ws:
        auth(ws, sid)
        assert started(ws) and slots.in_use == 1
        finish(ws)
    assert slots.in_use == 0


def test_a_client_disconnect_mid_interview_releases_the_slot(
    client: TestClient,  # noqa: F811
    db: Db,  # noqa: F811
) -> None:
    sid = new_session(db)
    with client.websocket_connect("/ws/call") as ws:
        auth(ws, sid)
        assert started(ws)
    for _ in range(100):  # the server notices the close on its own loop
        if slots.in_use == 0:
            break
        time.sleep(0.01)
    assert slots.in_use == 0 and status(db, sid) == "ABORTED"


def test_an_exception_inside_run_session_releases_the_slot(
    client: TestClient,  # noqa: F811
    db: Db,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def boom(*_a: Any, **_k: Any) -> str:
        assert slots.in_use == 1
        raise RuntimeError("boom")

    monkeypatch.setattr(call_route, "run_session", boom)
    sid = new_session(db)
    with client.websocket_connect("/ws/call") as ws:
        auth(ws, sid)
        with pytest.raises(WebSocketDisconnect) as e:
            ws.receive_text()
    assert e.value.code == 1011 and slots.in_use == 0


def test_a_refusal_is_4429_leaves_the_row_and_leaks_no_slot_and_reconnect_works(
    client: TestClient,  # noqa: F811
    db: Db,  # noqa: F811
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="app.ws")
    first, second = new_session(db), new_session(db, "user-2")
    with client.websocket_connect("/ws/call") as ws1:
        auth(ws1, first)
        assert started(ws1)
        with client.websocket_connect("/ws/call") as ws2:
            auth(ws2, second, "user-2")
            assert not started(ws2)  # closed 4429 "interviewer busy"
        assert slots.in_use == 1 and status(db, second) == "IN_PROGRESS"
        # nothing started for the refused attempt: no interview log, no Brain, no Live
        assert list((log_dir() / "interviews").glob(f"*_{second}.*")) == []
        finish(ws1)
    assert slots.in_use == 0
    with client.websocket_connect("/ws/call") as ws2:  # the same session id, now a slot is free
        auth(ws2, second, "user-2")
        assert started(ws2)
        finish(ws2)
    assert slots.in_use == 0
    msgs = [r.getMessage() for r in caplog.records if r.name == "app.ws"]
    assert f"interview={second} refused: interviewer busy (1/1 in use)" in msgs
    assert f"interview={first} slot taken (1/1 in use)" in msgs
    assert f"interview={first} slot released (0/1 in use)" in msgs
    refused = [r for r in caplog.records if "refused: interviewer busy" in r.getMessage()]
    assert all(r.levelno == logging.WARNING for r in refused)
    assert any("ws/call closing code=4429" in m and "interviewer busy" in m for m in msgs)


def test_two_racing_sockets_get_one_slot(client: TestClient, db: Db) -> None:  # noqa: F811
    a, b = new_session(db), new_session(db, "user-2")
    with (
        client.websocket_connect("/ws/call") as ws1,
        client.websocket_connect("/ws/call") as ws2,
    ):
        auth(ws1, a)
        auth(ws2, b, "user-2")
        got = [started(ws1), started(ws2)]
        assert sorted(got) == [False, True] and slots.in_use == 1
        finish(ws1 if got[0] else ws2)
    assert slots.in_use == 0


def test_cap_0_means_unlimited(
    client: TestClient,  # noqa: F811
    db: Db,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MAX_CONCURRENT_INTERVIEWS", "0")
    get_settings.cache_clear()
    a, b, c = new_session(db), new_session(db, "user-2"), new_session(db, "user-3")
    with (
        client.websocket_connect("/ws/call") as ws1,
        client.websocket_connect("/ws/call") as ws2,
        client.websocket_connect("/ws/call") as ws3,
    ):
        for ws, sid, user in ((ws1, a, "user-1"), (ws2, b, "user-2"), (ws3, c, "user-3")):
            auth(ws, sid, user)
        assert started(ws1) and started(ws2) and started(ws3) and slots.in_use == 3
        for ws in (ws1, ws2, ws3):
            finish(ws)
    assert slots.in_use == 0


def test_the_dev_room_shares_the_cap(
    client: TestClient,  # noqa: F811
    db: Db,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(dev_route, "LiveBridge", lambda call, settings: FakeBridge(call))
    dev_app = FastAPI()
    dev_app.include_router(dev_route.router)
    sid = new_session(db)
    with client.websocket_connect("/ws/call") as ws1, TestClient(dev_app) as dev:
        auth(ws1, sid)
        assert started(ws1)
        with dev.websocket_connect("/ws/dev") as ws2:
            ws2.send_text(json.dumps({"event": "hello", "name": "Sam"}))
            with pytest.raises(WebSocketDisconnect) as e:
                while True:
                    ws2.receive_text()
        assert (e.value.code, e.value.reason) == (4429, "interviewer busy")
        assert slots.in_use == 1
        finish(ws1)
    assert slots.in_use == 0


def test_acquire_and_release_counts() -> None:
    s = InterviewSlots()
    assert s.acquire("a") and not s.acquire("b") and s.in_use == 1
    s.release("a")
    assert s.in_use == 0 and s.acquire("b")
    s.release("b")
    s.release("b")  # an extra release never goes below zero
    assert s.in_use == 0


def test_the_cap_is_in_the_startup_log() -> None:
    from app.config import Settings
    from app.netconfig import startup_checks

    on = Settings(_env_file=None, LM_FAKE=False, MAX_CONCURRENT_INTERVIEWS=1)  # type: ignore[call-arg]
    off = Settings(_env_file=None, LM_FAKE=False, MAX_CONCURRENT_INTERVIEWS=0)  # type: ignore[call-arg]
    assert "max_concurrent_interviews=1" in startup_checks(on)[0]
    assert "max_concurrent_interviews=unlimited" in startup_checks(off)[0]
