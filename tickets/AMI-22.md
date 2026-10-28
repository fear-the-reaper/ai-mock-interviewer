Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md

# AMI-22: Dev room — minimal HTML page + unauthenticated dev WebSocket (3 pts, blocked by: AMI-09, AMI-14)

## Summary

A throwaway, very basic browser UI so the owner can hold a spoken interview against the real Live bridge and Brain before the SvelteKit app, auth or Supabase exist. One static HTML file served by FastAPI at `/dev`, and a dev-only WebSocket at `/ws/dev` that uses `samples/bank.json` and `samples/rubric.json`, no JWT, no database. It speaks exactly the protocol table from the overview (plus one dev-only `report` event), so the later SvelteKit room (AMI-13) works against the real `/ws/call` without changes. Enabled only when `DEV_ROOM=1`.

## Implementation Steps

1. **Dev WebSocket** — `backend/app/routes/dev.py`
   - `@router.websocket("/ws/dev")`, registered in `main.py` only if `get_settings().DEV_ROOM` is true (add `DEV_ROOM: bool = False` to `config.py`).
   - On connect: accept; no `auth` frame required (ignore one if sent). Build `Call(interview_id=f"dev-{uuid4().hex[:8]}", user_id="dev")`, `Brain(load_bank(SAMPLES/"bank.json"), load_rubric(SAMPLES/"rubric.json"))`, `LiveBridge(call, settings)`, and `InterviewLoop(call, bridge, brain, hooks=LogHooks())` where `LogHooks` just logs through `get_logger("db")` (no persistence).
   - Run the same TaskGroup shape AMI-11 will use: client-reader task (binary → `call.to_live`; JSON `playback_done`/`end` → `call.inbox`), client-writer task (`call.to_client` → socket, bytes as binary, dicts as JSON), bridge task, loop task. When the loop returns a status: send `{event:"ended", status}`; if status is `COMPLETE`, `report = await brain.finish(call.interview_id)` and send `{event:"report", report: report.model_dump()}` (dev-only extension); close 1000.
   - Log every protocol event through `get_logger("ws")`.
   - Extract the TaskGroup wiring into `backend/app/routes/_session.py: run_session(ws, call, bridge, brain, hooks)` so AMI-11 reuses it with auth and DbHooks in front.

2. **Static page** — `backend/app/static/dev.html`, served by `@app.get("/dev")` returning `FileResponse` (only when `DEV_ROOM`). Plain HTML + one inline `<script>`; no build step, no framework.
   - Controls: **Start** (creates `AudioContext` on the click, opens the socket to `ws://<host>/ws/dev`), **End** (`{event:"end"}`), a headphones note, `Question n of N`, an inactivity banner with `seconds_left`, a status line, and a `<pre id="log">` that appends every JSON event received and the final report JSON.
   - Mic: `getUserMedia({audio:{echoCancellation:true, noiseSuppression:true, autoGainControl:true, channelCount:1}})`; an `AudioWorklet` loaded from a Blob URL that downsamples `context.sampleRate` → 16 kHz (simple decimation with linear interpolation) and posts Int16 PCM frames of 320 samples (20 ms); each frame is sent as a binary WebSocket message.
   - Playback: queue of 24 kHz Int16 chunks; each becomes an `AudioBuffer` (Int16 → Float32 / 32768) scheduled with `AudioBufferSourceNode.start(nextTime)`, `nextTime = max(nextTime, ctx.currentTime) + duration`; on the last scheduled source's `onended` with an empty queue, send `{event:"playback_done"}`. `interrupted` → stop every scheduled source, clear the queue, reset `nextTime`.
   - `ended` → stop mic, close socket, show the status; `report` → pretty-print into the log panel.
   - Keep it under ~200 lines; it is a tool, not a product.

3. **Makefile** — `make dev-room`: `DEV_ROOM=1 uvicorn app.main:app --reload --port 8000` from `backend/`, and print "open http://localhost:8000/dev".

4. **Playwright smoke (optional, manual)** — `backend/scripts/dev_room_check.md`: steps to open `/dev` with Chromium's fake media stream flags and a WAV, confirm the counter advances and `[live]`/`[brain]`/`[lm]` lines appear in the server terminal.

## Files to Modify

| File | Action | Description |
|------|--------|-------------|
| `backend/app/config.py` | Modify | `DEV_ROOM: bool = False` |
| `backend/app/routes/_session.py` | Create | `run_session` TaskGroup wiring shared with AMI-11 |
| `backend/app/routes/dev.py` | Create | `/ws/dev` unauthenticated dev socket on sample bank/rubric |
| `backend/app/static/dev.html` | Create | Minimal room page |
| `backend/app/main.py` | Modify | Mount `/dev` and the dev router when `DEV_ROOM` |
| `Makefile` | Modify | `dev-room` target |
| `backend/tests/test_dev_room.py` | Create | Route gating + protocol test with fakes |

## Tests

### File: `backend/tests/test_dev_room.py`

```python
import json

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("DEV_ROOM", "1")
    monkeypatch.setenv("LM_FAKE", "1")
    get_settings.cache_clear()
    from importlib import reload
    import app.main as main
    reload(main)
    yield TestClient(main.app)
    get_settings.cache_clear()


def test_dev_page_served_only_when_enabled(client, monkeypatch):
    assert client.get("/dev").status_code == 200
    assert b"<script" in client.get("/dev").content


def test_dev_page_absent_by_default(monkeypatch):
    monkeypatch.delenv("DEV_ROOM", raising=False)
    get_settings.cache_clear()
    from importlib import reload
    import app.main as main
    reload(main)
    assert TestClient(main.app).get("/dev").status_code == 404


def test_dev_socket_speaks_protocol_with_fake_bridge(client, monkeypatch):
    """Uses tests/fakes/ws.py FakeBridge from AMI-14: greeting → progress → end → ended."""
    from tests.fakes.ws import FakeBridge
    import app.routes.dev as dev
    monkeypatch.setattr(dev, "LiveBridge", lambda call, settings: FakeBridge(call))
    with client.websocket_connect("/ws/dev") as ws:
        first = json.loads(ws.receive_text())
        assert first["event"] == "progress" and first["position"] == 1
        ws.send_text(json.dumps({"event": "end"}))
        msgs = []
        while True:
            m = ws.receive()
            if "text" in m:
                msgs.append(json.loads(m["text"]))
                if msgs[-1]["event"] == "ended":
                    break
        assert msgs[-1]["status"] == "ABORTED"
```

## Acceptance Criteria

- [ ] With `DEV_ROOM=1`, `/dev` serves the page and `/ws/dev` runs an interview on the sample bank with the real `LiveBridge` and `Brain`; without it both are 404
- [ ] The page captures the mic at 16 kHz, plays 24 kHz audio gaplessly, flushes on `interrupted`, sends `playback_done`, shows the counter and the inactivity banner, and prints every event and the final report in the log panel
- [ ] `/ws/dev` and the future `/ws/call` share `run_session`
- [ ] Server terminal shows interleaved `[ws]`, `[live]`, `[brain]`, `[lm]` lines during a run
- [ ] All tests passing (`make test`)
- [ ] No type errors (`cd backend && mypy app` or `ruff check`)
