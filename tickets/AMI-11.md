Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md

# AMI-11: WebSocket route `routes/call.py` with JWT auth and the interview task group (5 pts, blocked by: AMI-08, AMI-09)

**Agent:** backend-developer · **Wave:** 5 · **Risk:** Medium

## Summary

`/ws/call`: the browser's single connection for an interview. The first frame must be `{event:"auth", interview_id, token}`; the Supabase JWT is verified (HS256, `SUPABASE_JWT_SECRET`, audience `authenticated`) and the interview row must belong to that user and be `IN_PROGRESS`. Then the route builds a `Call`, a `LiveBridge` and the Brain loop (AMI-14 supplies it; until then the factory raises and only the auth tests run) and runs them in an `asyncio.TaskGroup` with two pumps: socket → `Call` (binary mic audio to `to_live`, `playback_done`/`end` to `inbox`) and `Call` → socket (binary audio and JSON events from `to_client`). The loop owns the ending: it queues `{event:"ended", status}`; the route flushes it and tears everything down.

Close codes: `4401` any auth failure (missing/late auth, bad token, wrong owner, unknown interview), `4409` interview not `IN_PROGRESS`, `1011` unexpected server error, `1000` normal end.

## Implementation Steps

1. **JWT helper** — `backend/app/auth.py` (also used by the REST routes in AMI-16)

   ```python
   from __future__ import annotations

   from typing import Any

   import jwt


   class AuthError(Exception):
       pass


   def verify_jwt(token: str, secret: str) -> dict[str, Any]:
       """Supabase access tokens: HS256, aud 'authenticated', sub = user id."""
       try:
           claims = jwt.decode(token, secret, algorithms=["HS256"], audience="authenticated")
       except jwt.PyJWTError as e:
           raise AuthError(str(e)) from e
       if not claims.get("sub"):
           raise AuthError("no sub")
       return claims
   ```

   Add `PyJWT>=2.8` to `backend/pyproject.toml`.

2. **Injectable collaborators** — `backend/app/routes/call.py`

   ```python
   from __future__ import annotations

   import asyncio
   import json
   import logging
   from dataclasses import dataclass
   from typing import Any, Callable, Protocol

   from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect

   from app.auth import AuthError, verify_jwt
   from app.call import Call, ClientEnd, InactivityClock, PlaybackDone, SocketClosed
   from app.config import Settings, get_settings
   from app.db import Db, get_db
   from app.live.session import LiveBridge

   log = logging.getLogger("app.ws")
   router = APIRouter()

   CLOSE_AUTH, CLOSE_STATE, CLOSE_ERROR, CLOSE_OK = 4401, 4409, 1011, 1000
   AUTH_TIMEOUT_S = 10


   class BridgeLike(Protocol):
       connected: asyncio.Event
       async def run(self) -> None: ...
       async def close(self) -> None: ...


   class LoopLike(Protocol):
       async def run(self) -> str: ...          # returns the final status


   @dataclass
   class CallDeps:
       make_bridge: Callable[[Call, Settings], BridgeLike]
       make_loop: Callable[[Call, BridgeLike, dict[str, Any], Settings], LoopLike]


   def _default_loop(call: Call, bridge: BridgeLike, interview: dict[str, Any], settings: Settings) -> LoopLike:
       # Wired in AMI-14: `from app.brain import InterviewLoop, Brain` ...
       raise NotImplementedError("InterviewLoop arrives with AMI-14")


   def get_call_deps() -> CallDeps:
       return CallDeps(make_bridge=lambda call, s: LiveBridge(call, s), make_loop=_default_loop)
   ```

3. **The endpoint**

   ```python
   @router.websocket("/ws/call")
   async def call_ws(ws: WebSocket, settings: Settings = Depends(get_settings),
                     db: Db = Depends(get_db), deps: CallDeps = Depends(get_call_deps)) -> None:
       await ws.accept()
       interview = await _authenticate(ws, settings, db)
       if interview is None:
           return
       call = Call(interview_id=interview["id"], user_id=interview["user_id"],
                   clock=InactivityClock(settings.INACTIVITY_WARN_S, settings.INACTIVITY_CANCEL_S))
       bridge = deps.make_bridge(call, settings)
       loop = deps.make_loop(call, bridge, interview, settings)
       status = "FAILED"
       try:
           async with asyncio.TaskGroup() as tg:
               reader = tg.create_task(_socket_to_call(ws, call), name="ws-reader")
               writer = tg.create_task(_call_to_socket(ws, call), name="ws-writer")
               bridge_task = tg.create_task(bridge.run(), name="live-bridge")
               loop_task = tg.create_task(loop.run(), name="brain-loop")
               status = await loop_task                         # loop queues `ended` before returning
               await call.to_client.join()                      # let the writer flush it
               for t in (reader, writer, bridge_task):
                   t.cancel()
       except* WebSocketDisconnect:
           log.info("ws: client disconnected interview=%s", call.interview_id)
       except* Exception as eg:
           log.exception("ws: interview %s failed: %s", call.interview_id, eg.exceptions)
           await _safe_close(ws, CLOSE_ERROR)
           return
       await _safe_close(ws, CLOSE_OK)
       log.info("ws: interview=%s ended status=%s", call.interview_id, status)


   async def _authenticate(ws: WebSocket, settings: Settings, db: Db) -> dict[str, Any] | None:
       try:
           raw = await asyncio.wait_for(ws.receive(), AUTH_TIMEOUT_S)
           first = json.loads(raw["text"]) if raw.get("text") else None
       except (TimeoutError, ValueError, KeyError, WebSocketDisconnect):
           await _safe_close(ws, CLOSE_AUTH)
           return None
       if not first or first.get("event") != "auth":
           await _safe_close(ws, CLOSE_AUTH)
           return None
       try:
           claims = verify_jwt(str(first.get("token", "")), settings.SUPABASE_JWT_SECRET)
       except AuthError as e:
           log.info("ws: bad token: %s", e)
           await _safe_close(ws, CLOSE_AUTH)
           return None
       interview = await db.get_interview(str(first.get("interview_id", "")))
       if interview is None or interview["user_id"] != claims["sub"]:
           await _safe_close(ws, CLOSE_AUTH)
           return None
       if interview["status"] != "IN_PROGRESS":
           await _safe_close(ws, CLOSE_STATE)
           return None
       return interview


   async def _socket_to_call(ws: WebSocket, call: Call) -> None:
       try:
           while True:
               msg = await ws.receive()
               if msg.get("type") == "websocket.disconnect":
                   raise WebSocketDisconnect(msg.get("code", 1000))
               if msg.get("bytes"):
                   await call.to_live.put(msg["bytes"])
               elif msg.get("text"):
                   ev = json.loads(msg["text"])
                   if ev.get("event") == "playback_done":
                       await call.inbox.put(PlaybackDone())
                   elif ev.get("event") == "end":
                       await call.inbox.put(ClientEnd())
                   else:
                       log.debug("ws: ignoring %s", ev)
       except WebSocketDisconnect:
           await call.inbox.put(SocketClosed())
           # Do not re-raise: the loop decides the ending (ABORTED) and the group exits normally.


   async def _call_to_socket(ws: WebSocket, call: Call) -> None:
       while True:
           item = await call.to_client.get()
           try:
               if isinstance(item, (bytes, bytearray)):
                   await ws.send_bytes(bytes(item))
               else:
                   await ws.send_json(item)
           except (WebSocketDisconnect, RuntimeError):
               pass                                             # socket gone; the reader reports it
           finally:
               call.to_client.task_done()


   async def _safe_close(ws: WebSocket, code: int) -> None:
       try:
           await ws.close(code=code)
       except Exception:
           pass
   ```

4. **Mount** — `backend/app/main.py`: `app.include_router(call_router)` (no prefix; the path is `/ws/call`).

5. **Fakes for tests** — `backend/tests/fakes/ws.py`

   ```python
   from __future__ import annotations

   import asyncio
   from typing import Any

   from app.call import Call, ClientEnd, PlaybackDone, SocketClosed


   class FakeBridge:
       def __init__(self, call: Call) -> None:
           self.call = call
           self.connected = asyncio.Event()
           self.closed = False

       async def run(self) -> None:
           self.connected.set()
           await asyncio.Event().wait()                         # until cancelled

       async def close(self) -> None:
           self.closed = True


   class ScriptedLoop:
       """Sends progress, echoes mic bytes back as audio, ends on playback_done / end / disconnect."""

       def __init__(self, call: Call, bridge: FakeBridge) -> None:
           self.call, self.bridge = call, bridge

       async def run(self) -> str:
           await self.bridge.connected.wait()
           await self.call.to_client.put({"event": "progress", "position": 1, "total": 3})
           echo = asyncio.create_task(self._echo())
           try:
               while True:
                   ev = await self.call.inbox.get()
                   if isinstance(ev, PlaybackDone):
                       status = "COMPLETE"
                       break
                   if isinstance(ev, ClientEnd) or isinstance(ev, SocketClosed):
                       status = "ABORTED"
                       break
           finally:
               echo.cancel()
           await self.bridge.close()
           await self.call.to_client.put({"event": "ended", "status": status})
           return status

       async def _echo(self) -> None:
           while True:
               chunk = await self.call.to_live.get()
               await self.call.to_client.put(b"out:" + chunk)
   ```

## Files to Modify

| File | Action | Description |
|------|--------|-------------|
| `backend/pyproject.toml` | Modify | add `PyJWT` |
| `backend/app/auth.py` | Create | `verify_jwt`, `AuthError` |
| `backend/app/routes/__init__.py` | Create | empty |
| `backend/app/routes/call.py` | Create | WebSocket endpoint, pumps, deps |
| `backend/app/main.py` | Modify | include router |
| `backend/tests/fakes/ws.py` | Create | `FakeBridge`, `ScriptedLoop` |
| `backend/tests/test_auth.py` | Create | JWT tests |
| `backend/tests/test_ws_call.py` | Create | Endpoint tests |

## Tests

### File: `backend/tests/test_auth.py`

```python
import time

import jwt
import pytest

from app.auth import AuthError, verify_jwt

SECRET = "test-secret"


def make_token(sub: str = "user-1", aud: str = "authenticated", secret: str = SECRET, exp_delta: int = 3600) -> str:
    return jwt.encode({"sub": sub, "aud": aud, "exp": int(time.time()) + exp_delta, "role": aud}, secret, algorithm="HS256")


def test_valid_token_returns_claims() -> None:
    assert verify_jwt(make_token("u-9"), SECRET)["sub"] == "u-9"


@pytest.mark.parametrize("token", [
    make_token(secret="wrong"),
    make_token(aud="anon"),
    make_token(exp_delta=-10),
    "not.a.jwt",
    make_token(sub=""),
])
def test_invalid_tokens_raise(token: str) -> None:
    with pytest.raises(AuthError):
        verify_jwt(token, SECRET)
```

### File: `backend/tests/test_ws_call.py`

```python
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.config import Settings, get_settings
from app.db import get_db
from app.routes.call import CallDeps, get_call_deps, router
from tests.fakes.ws import FakeBridge, ScriptedLoop
from tests.test_auth import SECRET, make_token

INTERVIEWS: dict[str, dict[str, Any]] = {
    "int-1": {"id": "int-1", "user_id": "user-1", "status": "IN_PROGRESS"},
    "int-done": {"id": "int-done", "user_id": "user-1", "status": "COMPLETE"},
}


class FakeDb:
    async def get_interview(self, interview_id: str) -> dict[str, Any] | None:
        return INTERVIEWS.get(interview_id)


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    for k, v in {"GOOGLE_CLOUD_PROJECT": "p", "GOOGLE_CLOUD_LOCATION": "l", "LM_MODEL": "m",
                 "SUPABASE_URL": "http://x", "SUPABASE_SERVICE_KEY": "k", "SUPABASE_JWT_SECRET": SECRET}.items():
        monkeypatch.setenv(k, v)
    get_settings.cache_clear()
    app = FastAPI()
    app.include_router(router)
    bridges: list[FakeBridge] = []

    def make_bridge(call, settings):
        b = FakeBridge(call)
        bridges.append(b)
        return b

    app.dependency_overrides[get_db] = lambda: FakeDb()
    app.dependency_overrides[get_call_deps] = lambda: CallDeps(
        make_bridge=make_bridge, make_loop=lambda call, bridge, interview, s: ScriptedLoop(call, bridge))
    c = TestClient(app)
    c.bridges = bridges  # type: ignore[attr-defined]
    return c


def _close_code(exc: WebSocketDisconnect) -> int:
    return exc.code


def test_first_frame_must_be_auth(client: TestClient) -> None:
    with pytest.raises(WebSocketDisconnect) as ei:
        with client.websocket_connect("/ws/call") as ws:
            ws.send_json({"event": "playback_done"})
            ws.receive_text()
    assert _close_code(ei.value) == 4401


def test_binary_first_frame_is_rejected(client: TestClient) -> None:
    with pytest.raises(WebSocketDisconnect) as ei:
        with client.websocket_connect("/ws/call") as ws:
            ws.send_bytes(b"\x00\x00")
            ws.receive_text()
    assert _close_code(ei.value) == 4401


def test_bad_token_closes_4401(client: TestClient) -> None:
    with pytest.raises(WebSocketDisconnect) as ei:
        with client.websocket_connect("/ws/call") as ws:
            ws.send_json({"event": "auth", "interview_id": "int-1", "token": make_token(secret="nope")})
            ws.receive_text()
    assert _close_code(ei.value) == 4401


def test_wrong_owner_closes_4401(client: TestClient) -> None:
    with pytest.raises(WebSocketDisconnect) as ei:
        with client.websocket_connect("/ws/call") as ws:
            ws.send_json({"event": "auth", "interview_id": "int-1", "token": make_token("someone-else")})
            ws.receive_text()
    assert _close_code(ei.value) == 4401


def test_unknown_interview_closes_4401(client: TestClient) -> None:
    with pytest.raises(WebSocketDisconnect) as ei:
        with client.websocket_connect("/ws/call") as ws:
            ws.send_json({"event": "auth", "interview_id": "nope", "token": make_token()})
            ws.receive_text()
    assert _close_code(ei.value) == 4401


def test_finished_interview_closes_4409(client: TestClient) -> None:
    with pytest.raises(WebSocketDisconnect) as ei:
        with client.websocket_connect("/ws/call") as ws:
            ws.send_json({"event": "auth", "interview_id": "int-done", "token": make_token()})
            ws.receive_text()
    assert _close_code(ei.value) == 4409


def test_happy_path_relays_every_message_type(client: TestClient) -> None:
    with client.websocket_connect("/ws/call") as ws:
        ws.send_json({"event": "auth", "interview_id": "int-1", "token": make_token()})
        assert ws.receive_json() == {"event": "progress", "position": 1, "total": 3}
        ws.send_bytes(b"\x01\x02\x03")                           # mic audio → to_live → echoed back
        assert ws.receive_bytes() == b"out:\x01\x02\x03"
        ws.send_json({"event": "playback_done"})
        assert ws.receive_json() == {"event": "ended", "status": "COMPLETE"}
        with pytest.raises(WebSocketDisconnect) as ei:
            ws.receive_text()
        assert _close_code(ei.value) == 1000
    assert client.bridges[0].closed is True  # type: ignore[attr-defined]


def test_end_event_aborts(client: TestClient) -> None:
    with client.websocket_connect("/ws/call") as ws:
        ws.send_json({"event": "auth", "interview_id": "int-1", "token": make_token()})
        ws.receive_json()
        ws.send_json({"event": "end"})
        assert ws.receive_json() == {"event": "ended", "status": "ABORTED"}


def test_client_disconnect_aborts_cleanly(client: TestClient) -> None:
    with client.websocket_connect("/ws/call") as ws:
        ws.send_json({"event": "auth", "interview_id": "int-1", "token": make_token()})
        ws.receive_json()
    # Leaving the context closes the socket; the loop must see SocketClosed and finish without raising.
    assert client.bridges[-1].closed is True  # type: ignore[attr-defined]
```

## Acceptance Criteria

- [ ] `/ws/call` requires `auth` as the first frame within 10 s; JWT verified HS256/`authenticated`; ownership and `IN_PROGRESS` checked
- [ ] Close codes: 4401 auth failures, 4409 wrong interview state, 1011 server error, 1000 normal end
- [ ] Binary frames → `call.to_live`; `playback_done` → `PlaybackDone`; `end` → `ClientEnd`; disconnect → `SocketClosed`
- [ ] `to_client` bytes → binary frames, dicts → JSON frames; `ended` is flushed before close
- [ ] Bridge and loop run in one `TaskGroup`; loop's return ends the interview; others are cancelled
- [ ] `app/auth.py` reusable by REST (AMI-16)
- [ ] All tests passing (`make test`)
- [ ] No type errors (`cd backend && mypy app` or `ruff check`)
