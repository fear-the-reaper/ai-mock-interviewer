"""`/ws/call` (AMI-11, AMI-37): auth frame with session_id (interview_id alias), close codes,
then the shared session with DbHooks, the Brain built from the session's interview snapshot."""

import asyncio
import json
import logging
import time
from collections.abc import Iterator
from typing import Any

import jwt
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.config import get_settings
from app.db import Db, get_db
from app.hooks import DbHooks
from app.main import app
from app.models import AnalysisOutput, CriterionScore, GradeOutput, QuestionResult, Report
from app.routes.call import get_bridge_factory
from tests.fakes.supabase import FakeSupabase
from tests.fakes.ws import FakeBridge
from tests.test_api import BANK, SECRET
from tests.v3_seed import RUBRIC, snapshot


def token(user: str = "user-1", **over: Any) -> str:
    claims = {
        "sub": user,
        "aud": "authenticated",
        "exp": int(time.time()) + 60,
        "user_metadata": {"full_name": "Test User"},  # AMI-32: the name is mandatory
        **over,
    }
    return jwt.encode(claims, SECRET, "HS256")


@pytest.fixture
def db() -> Db:
    return Db(FakeSupabase())


@pytest.fixture
def interview_id(db: Db) -> str:
    """A session (the name stays: the auth frame's old key is still accepted)."""

    async def seed() -> str:
        row = await db.insert_session("user-1", None, snapshot(), RUBRIC)
        return str(row["id"])

    return asyncio.run(seed())


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, db: Db) -> Iterator[TestClient]:
    monkeypatch.setenv("SUPABASE_JWT_SECRET", SECRET)
    get_settings.cache_clear()

    async def fake_db() -> Db:
        return db

    app.dependency_overrides[get_db] = fake_db
    app.dependency_overrides[get_bridge_factory] = lambda: lambda call, s: FakeBridge(call)
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    get_settings.cache_clear()


def _close_code(ws: Any) -> int:
    with pytest.raises(WebSocketDisconnect) as e:
        ws.receive_text()
    return int(e.value.code)


def test_first_frame_must_be_auth(client: TestClient) -> None:
    with client.websocket_connect("/ws/call") as ws:
        ws.send_text(json.dumps({"event": "end"}))
        assert _close_code(ws) == 4401


def test_bad_token_closes_4401(client: TestClient, interview_id: str) -> None:
    with client.websocket_connect("/ws/call") as ws:
        ws.send_text(json.dumps({"event": "auth", "interview_id": interview_id, "token": "x"}))
        assert _close_code(ws) == 4401


def test_wrong_owner_or_unknown_interview_closes_4401(
    client: TestClient, interview_id: str
) -> None:
    with client.websocket_connect("/ws/call") as ws:
        ws.send_text(
            json.dumps({"event": "auth", "interview_id": interview_id, "token": token("user-2")})
        )
        assert _close_code(ws) == 4401
    with client.websocket_connect("/ws/call") as ws:
        ws.send_text(json.dumps({"event": "auth", "interview_id": "nope", "token": token()}))
        assert _close_code(ws) == 4401


def test_not_in_progress_closes_4409(client: TestClient, db: Db, interview_id: str) -> None:
    asyncio.run(db.set_status(interview_id, "COMPLETE", ended=True))
    with client.websocket_connect("/ws/call") as ws:
        ws.send_text(json.dumps({"event": "auth", "interview_id": interview_id, "token": token()}))
        assert _close_code(ws) == 4409


def test_authenticated_session_runs_and_persists_status(
    client: TestClient, db: Db, interview_id: str
) -> None:
    with client.websocket_connect("/ws/call") as ws:
        ws.send_text(json.dumps({"event": "auth", "interview_id": interview_id, "token": token()}))
        first = json.loads(ws.receive_text())
        assert first == {"event": "progress", "position": 0, "total": 1}  # no log_file event
        ws.send_bytes(b"\x00\x01" * 160)
        ws.send_text(json.dumps({"event": "end"}))
        msgs = []
        while True:
            m = ws.receive()
            if m.get("text"):
                msgs.append(json.loads(m["text"]))
                if msgs[-1]["event"] == "ended":
                    break
        assert msgs[-1]["status"] == "ABORTED"
    row = asyncio.run(db.get_session(interview_id))
    assert row is not None and row["status"] == "ABORTED" and row["ended_at"]


def test_ping_is_accepted_silently_and_the_client_address_is_logged(
    client: TestClient, interview_id: str, caplog: pytest.LogCaptureFixture
) -> None:
    """AMI-55: the 25 s keep-alive gets no reply and no INFO/WARNING line."""
    caplog.set_level(logging.DEBUG, logger="app.ws")
    with client.websocket_connect("/ws/call") as ws:
        ws.send_text(json.dumps({"event": "auth", "interview_id": interview_id, "token": token()}))
        assert json.loads(ws.receive_text())["event"] == "progress"
        for _ in range(3):
            ws.send_text(json.dumps({"event": "ping"}))
        ws.send_text(json.dumps({"event": "end"}))
        events = []
        while (m := json.loads(ws.receive_text()))["event"] != "ended":
            events.append(m["event"])
    assert "pong" not in events and all(e != "ping" for e in events)
    pings = [r for r in caplog.records if "← ping" in r.getMessage()]
    assert len(pings) == 3 and all(r.levelno == logging.DEBUG for r in pings)
    assert not any("unknown client event" in r.getMessage() for r in caplog.records)
    # TestClient connects as "testclient"; behind Caddy this is the X-Forwarded-For address.
    assert any(
        "authenticated user=user-1 client=testclient" in r.getMessage() for r in caplog.records
    )


@pytest.mark.parametrize("key", ["session_id", "interview_id"])
def test_auth_takes_session_id_or_the_old_alias(client: TestClient, db: Db, key: str) -> None:
    sid = str(asyncio.run(db.insert_session("user-1", None, snapshot(n=2), RUBRIC))["id"])
    with client.websocket_connect("/ws/call") as ws:
        ws.send_text(json.dumps({"event": "auth", key: sid, "token": token()}))
        assert json.loads(ws.receive_text()) == {"event": "progress", "position": 0, "total": 2}
        ws.send_text(json.dumps({"event": "end"}))
        while json.loads(ws.receive_text())["event"] != "ended":
            pass


def test_a_session_from_before_ami37_still_runs(client: TestClient, db: Db) -> None:
    sid = str(asyncio.run(db.insert_session("user-1", None, BANK, RUBRIC))["id"])
    with client.websocket_connect("/ws/call") as ws:
        ws.send_text(json.dumps({"event": "auth", "session_id": sid, "token": token()}))
        assert json.loads(ws.receive_text())["event"] == "progress"
        ws.send_text(json.dumps({"event": "end"}))
        while json.loads(ws.receive_text())["event"] != "ended":
            pass


def test_db_hooks_write_the_three_points(db: Db, interview_id: str) -> None:
    hooks = DbHooks(db)
    q = QuestionResult(
        position=1,
        question_id="q1",
        asked_text="Tell me about yourself.",
        result=GradeOutput(transcript="t", criteria=[CriterionScore(id="depth", score=3)]),
        score=3.0,
        status="graded",
    )
    rep = Report(
        interview_id=interview_id,
        overall_score=3.0,
        criteria={"depth": 3.0},
        questions=[q],
        analysis=AnalysisOutput(summary="s"),
        prompt_version="analyze-v1",
    )

    async def run() -> tuple[Any, Any, Any]:
        await hooks.on_status(interview_id, "ANALYZING")
        await hooks.on_question_graded(interview_id, q)
        await hooks.on_report(rep)
        await hooks.on_status(interview_id, "COMPLETE", ended=True)
        return (
            await db.get_session(interview_id),
            await db.list_session_questions(interview_id),
            await db.get_report(interview_id),
        )

    row, qs, r = asyncio.run(run())
    assert row["status"] == "COMPLETE" and row["ended_at"]
    assert qs[0]["question_id"] == "q1" and qs[0]["score"] == 3.0
    assert r["overall_score"] == 3.0 and r["analysis"]["summary"] == "s"


def test_the_session_persona_reaches_the_live_bridge(
    monkeypatch: pytest.MonkeyPatch, db: Db
) -> None:
    """AMI-38: voice-v3 gets the persona from the session snapshot (through the Call)."""
    snap = {**snapshot(), "interviewer_persona": "Maya, a direct hiring manager."}
    sid = str(asyncio.run(db.insert_session("user-1", None, snap, RUBRIC))["id"])
    calls: list[Any] = []
    monkeypatch.setenv("SUPABASE_JWT_SECRET", SECRET)
    get_settings.cache_clear()

    async def fake_db() -> Db:
        return db

    def bridge(call: Any, s: Any) -> FakeBridge:
        calls.append(call)
        return FakeBridge(call)

    app.dependency_overrides[get_db] = fake_db
    app.dependency_overrides[get_bridge_factory] = lambda: bridge
    try:
        with TestClient(app) as c, c.websocket_connect("/ws/call") as ws:
            ws.send_text(json.dumps({"event": "auth", "session_id": sid, "token": token()}))
            assert json.loads(ws.receive_text())["event"] == "progress"
            ws.send_text(json.dumps({"event": "end"}))
            while json.loads(ws.receive_text())["event"] != "ended":
                pass
    finally:
        app.dependency_overrides.clear()
        get_settings.cache_clear()
    assert calls and calls[0].persona == "Maya, a direct hiring manager."
