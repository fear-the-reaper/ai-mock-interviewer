Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md

# AMI-09: Live bridge — session config, audio relay, `interrupted`, output gate, turn metrics (8 pts, blocked by: AMI-08)

**Agent:** backend-developer · **Wave:** 4 · **Risk:** High

## Summary

`app/live/session.py`: one `LiveBridge` per interview that opens the `gemini-3.8-live` session with the exact config from the overview, relays mic audio up and interviewer audio down, keeps the per-answer buffer, forwards `interrupted`, stores the session-resumption handle and reconnects, and enforces the **output gate**: within a Live turn, audio reaches the browser only after Live has called `next_line` in that turn. Before the call, up to two seconds of audio is *held* as a possible acknowledgement and flushed when the call arrives; more than two seconds is dropped; a turn that ends with audio and no call is discarded, logged as off-script, and answered with the text turn `Call next_line now.`

The bridge does **not** decide what to say. It puts `ToolCall` on `call.inbox`; the Brain loop (AMI-14) answers through `bridge.send_tool_response(...)`. That split keeps the gate testable without a Brain.

Per turn it logs: end-of-speech → tool-call ms, Check ∥ Flow ms (tool call → tool response), running off-script count, and fidelity (difflib ratio of the output transcript vs `say`).

### Gate decision (record in DECISIONS.md)

The overview says an acknowledgement under two seconds is "let through". We hold it until the tool call instead of streaming it, so the browser never hears a syllable Live produced before calling `next_line`. The cost is a few hundred ms of extra latency on the "Okay."; the benefit is the hard guarantee the overview asks for ("never an unapproved line").

## Implementation Steps

1. **Session protocol and config builder** — `backend/app/live/session.py` (top of file)

   ```python
   from __future__ import annotations

   import asyncio
   import contextlib
   import difflib
   import logging
   import re
   import time
   from contextlib import asynccontextmanager
   from typing import Any, AsyncIterator, Callable, Protocol

   from google import genai
   from google.genai import types

   from app.call import Call, InputTranscript, LiveError, ToolCall, TurnComplete
   from app.config import Settings
   from app.live.prompt import INTERVIEWER_VOICE_PROMPT
   from app.live.tools import TOOLS_CONFIG, is_next_line, next_line_response

   log = logging.getLogger("app.live")

   IN_MIME = "audio/pcm;rate=16000"
   OUT_BYTES_PER_S = 24_000 * 2            # 24 kHz, 16-bit mono
   ACK_MAX_BYTES = 2 * OUT_BYTES_PER_S     # "an acknowledgement under two seconds"
   REPROMPT_TEXT = "Call next_line now."
   SILENT_TEXT = "[silent 60s]"
   BEGIN_TEXT = "Begin."
   MAX_RECONNECTS = 3
   FIDELITY_WARN_BELOW = 0.8


   class LiveSessionLike(Protocol):
       async def send_realtime_input(self, *, audio: types.Blob) -> None: ...
       async def send_client_content(self, *, turns: Any, turn_complete: bool = True) -> None: ...
       async def send_tool_response(self, *, function_responses: list[types.FunctionResponse]) -> None: ...
       def receive(self) -> AsyncIterator[Any]: ...


   # connect(config) -> async context manager yielding a LiveSessionLike
   ConnectFn = Callable[[dict[str, Any]], Any]


   def build_config(settings: Settings, resume_handle: str | None = None) -> dict[str, Any]:
       """Exactly the overview's Live 'Setup' block, plus the resumption handle on reconnect."""
       cfg: dict[str, Any] = {
           "response_modalities": ["AUDIO"],
           "input_audio_transcription": {},
           "output_audio_transcription": {},
           "session_resumption": {} if resume_handle is None else {"handle": resume_handle},
           "context_window_compression": {"sliding_window": {}},
           "realtime_input_config": {
               "automatic_activity_detection": {
                   "end_of_speech_sensitivity": "END_SENSITIVITY_LOW",
                   "silence_duration_ms": settings.VAD_SILENCE_MS,
                   "prefix_padding_ms": 300,
               }
           },
           "tools": TOOLS_CONFIG,
           "system_instruction": INTERVIEWER_VOICE_PROMPT,
       }
       return cfg


   def default_connect(settings: Settings) -> ConnectFn:
       client = genai.Client(vertexai=True, project=settings.GOOGLE_CLOUD_PROJECT,
                             location=settings.GOOGLE_CLOUD_LOCATION)

       @asynccontextmanager
       async def connect(config: dict[str, Any]) -> AsyncIterator[LiveSessionLike]:
           async with client.aio.live.connect(model=settings.LIVE_MODEL, config=config) as session:
               yield session

       return connect


   _ws = re.compile(r"[^a-z0-9 ]+")


   def _norm(s: str) -> str:
       return " ".join(_ws.sub(" ", s.lower()).split())
   ```

2. **Turn state and the bridge**

   ```python
   class TurnState:
       def __init__(self, index: int) -> None:
           self.index = index
           self.tool_called = False
           self.had_audio = False
           self.held = bytearray()        # pre-tool-call audio (candidate acknowledgement)
           self.overflow = False          # pre-tool-call audio exceeded ACK_MAX_BYTES → drop rest
           self.output_transcript: list[str] = []
           self.said: str | None = None   # `say` returned for this turn (fidelity check)
           self.eos_to_tool_ms: float | None = None
           self.brain_ms: float | None = None


   class LiveBridge:
       def __init__(self, call: Call, settings: Settings, *, connect: ConnectFn | None = None,
                    now: Callable[[], float] = time.monotonic) -> None:
           self.call = call
           self.settings = settings
           self._connect = connect or default_connect(settings)
           self._now = now
           self.connected = asyncio.Event()
           self.resume_handle: str | None = None
           self.off_script_turns = 0
           self.turn_log: list[dict[str, Any]] = []
           self._turn = TurnState(0)
           self._pending_nudge = False
           self._last_speech_at: float | None = None
           self._tool_call_at: float | None = None
           self._session: LiveSessionLike | None = None
           self._closing = asyncio.Event()

       # ---- lifecycle -----------------------------------------------------------
       async def run(self) -> None:
           attempts = 0
           while not self._closing.is_set():
               try:
                   async with self._connect(build_config(self.settings, self.resume_handle)) as session:
                       self._session = session
                       self.connected.set()
                       attempts = 0
                       await self._run_session(session)
                       return                              # receive loop ended cleanly
               except asyncio.CancelledError:
                   raise
               except Exception as exc:                    # connection dropped / server error
                   self.connected.clear()
                   attempts += 1
                   if self.resume_handle and attempts <= MAX_RECONNECTS and not self._closing.is_set():
                       log.warning("live: reconnecting (%d/%d) with resumption handle: %s",
                                   attempts, MAX_RECONNECTS, exc)
                       await asyncio.sleep(0.5 * attempts)
                       continue
                   log.error("live: session failed: %s", exc)
                   await self.call.inbox.put(LiveError(exc))
                   return

       async def _run_session(self, session: LiveSessionLike) -> None:
           mic = asyncio.create_task(self._pump_mic(session), name="live-mic")
           try:
               await self._receive(session)
           finally:
               mic.cancel()
               with contextlib.suppress(asyncio.CancelledError):
                   await mic

       async def close(self) -> None:
           """Stop after the current message; the route's TaskGroup cancels run() if it lingers."""
           self._closing.set()
           s = self._session
           if s is not None and hasattr(s, "close"):
               with contextlib.suppress(Exception):
                   await s.close()  # type: ignore[attr-defined]

       # ---- outbound ------------------------------------------------------------
       async def send_text(self, text: str) -> None:
           """'Begin.', '[silent 60s]', 'Call next_line now.'"""
           if text == SILENT_TEXT:
               self._pending_nudge = True
           assert self._session is not None
           await self._session.send_client_content(
               turns=[types.Content(role="user", parts=[types.Part(text=text)])], turn_complete=True)

       async def send_tool_response(self, call_id: str, say: str, end: bool) -> None:
           t = self._turn
           t.said = say
           if self._tool_call_at is not None:
               t.brain_ms = (self._now() - self._tool_call_at) * 1000
           assert self._session is not None
           await self._session.send_tool_response(function_responses=[next_line_response(call_id, say, end)])

       # ---- mic → Live ----------------------------------------------------------
       async def _pump_mic(self, session: LiveSessionLike) -> None:
           while True:
               chunk = await self.call.to_live.get()
               if not chunk:
                   continue
               self.call.answer_buffer.extend(chunk)      # the copy kept for Check/Flow/grading
               await session.send_realtime_input(audio=types.Blob(data=chunk, mime_type=IN_MIME))

       # ---- Live → us -----------------------------------------------------------
       async def _receive(self, session: LiveSessionLike) -> None:
           async for msg in session.receive():
               if self._closing.is_set():
                   return
               tc = getattr(msg, "tool_call", None)
               if tc is not None and getattr(tc, "function_calls", None):
                   for fc in tc.function_calls:
                       if is_next_line(fc):
                           await self._on_tool_call(fc.id)
                   continue
               upd = getattr(msg, "session_resumption_update", None)
               if upd is not None and getattr(upd, "resumable", False) and getattr(upd, "new_handle", None):
                   self.resume_handle = upd.new_handle
               if getattr(msg, "go_away", None) is not None:
                   log.warning("live: go_away received; will reconnect with handle=%s", bool(self.resume_handle))
               sc = getattr(msg, "server_content", None)
               if sc is None:
                   continue
               it = getattr(sc, "input_transcription", None)
               if it is not None and getattr(it, "text", None):
                   self._last_speech_at = self._now()
                   await self.call.inbox.put(InputTranscript(text=it.text, at=self._last_speech_at))
               ot = getattr(sc, "output_transcription", None)
               if ot is not None and getattr(ot, "text", None):
                   self._turn.output_transcript.append(ot.text)
               if getattr(sc, "interrupted", False):
                   await self.call.to_client.put({"event": "interrupted"})
                   await self._end_turn(session, interrupted=True)
                   continue
               mt = getattr(sc, "model_turn", None)
               if mt is not None:
                   for part in getattr(mt, "parts", None) or []:
                       data = getattr(getattr(part, "inline_data", None), "data", None)
                       if data:
                           await self._gate(data)
               if getattr(sc, "turn_complete", False):
                   await self._end_turn(session)

       async def _on_tool_call(self, call_id: str) -> None:
           t = self._turn
           now = self._now()
           t.tool_called = True
           self._tool_call_at = now
           if self._last_speech_at is not None:
               t.eos_to_tool_ms = (now - self._last_speech_at) * 1000
           if t.held:                                     # the ≤2 s acknowledgement, now approved
               await self.call.to_client.put(bytes(t.held))
               t.held.clear()
           nudge, self._pending_nudge = self._pending_nudge, False
           await self.call.inbox.put(ToolCall(id=call_id, nudge=nudge))

       async def _gate(self, data: bytes) -> None:
           """Output gate: forward only after next_line was called in this turn."""
           t = self._turn
           t.had_audio = True
           if t.tool_called:
               await self.call.to_client.put(data)
               return
           if t.overflow:
               return
           t.held.extend(data)
           if len(t.held) > ACK_MAX_BYTES:
               t.overflow = True
               t.held.clear()
               log.warning("gate: turn=%d dropped pre-tool audio over 2 s", t.index)

       async def _end_turn(self, session: LiveSessionLike, *, interrupted: bool = False) -> None:
           t = self._turn
           transcript = "".join(t.output_transcript).strip()
           fidelity: float | None = None
           if t.said is not None and (t.said or transcript):
               fidelity = difflib.SequenceMatcher(None, _norm(t.said), _norm(transcript)).ratio()
               if fidelity < FIDELITY_WARN_BELOW:
                   log.warning("fidelity: turn=%d ratio=%.2f say=%r heard=%r", t.index, fidelity, t.said, transcript)
           off_script = t.had_audio and not t.tool_called
           if off_script:
               self.off_script_turns += 1
               t.held.clear()
               log.warning("off-script: turn=%d audio with no next_line call; discarded", t.index)
               if not interrupted:
                   await session.send_client_content(
                       turns=[types.Content(role="user", parts=[types.Part(text=REPROMPT_TEXT)])],
                       turn_complete=True)
           entry = {
               "turn": t.index, "interrupted": interrupted, "off_script": off_script,
               "eos_to_tool_ms": t.eos_to_tool_ms, "brain_ms": t.brain_ms,
               "off_script_total": self.off_script_turns, "fidelity": fidelity,
               "say": t.said, "heard": transcript,
           }
           self.turn_log.append(entry)
           log.info("turn=%d eos_to_tool_ms=%s brain_ms=%s off_script_total=%d fidelity=%s",
                    t.index, _fmt(t.eos_to_tool_ms), _fmt(t.brain_ms), self.off_script_turns, _fmt(fidelity))
           await self.call.inbox.put(TurnComplete(output_transcript=transcript))
           self._turn = TurnState(t.index + 1)
           self._tool_call_at = None


   def _fmt(v: float | None) -> str:
       return "-" if v is None else f"{v:.0f}" if v > 1 else f"{v:.2f}"
   ```

   Behaviour notes:
   - The answer buffer is **never** cleared here. The Brain loop clears it after a real answer (AMI-14), so interrupting speech after the tool call lands in the next answer, as the overview requires.
   - `send_text(SILENT_TEXT)` sets the nudge flag that rides on the next `ToolCall`.
   - On `interrupted` the turn is ended with its partial output transcript; the asked text recorded is what was actually heard.

3. **Logging config** — in `backend/app/main.py` (AMI-01 created it) make sure `app.live` logs at INFO so the per-turn line shows in `make dev`.

4. **Test fakes** — `backend/tests/fakes/live.py` (shared with AMI-11/AMI-14):

   ```python
   from __future__ import annotations

   import asyncio
   from contextlib import asynccontextmanager
   from types import SimpleNamespace
   from typing import Any, AsyncIterator

   OUT_BPS = 48_000


   def sc(**kw: Any) -> SimpleNamespace:
       base = dict(model_turn=None, interrupted=False, turn_complete=False,
                   input_transcription=None, output_transcription=None)
       base.update(kw)
       return SimpleNamespace(server_content=SimpleNamespace(**base), tool_call=None,
                              session_resumption_update=None, go_away=None)


   def audio_msg(seconds: float, byte: bytes = b"\x01") -> SimpleNamespace:
       data = byte * int(seconds * OUT_BPS)
       return sc(model_turn=SimpleNamespace(parts=[SimpleNamespace(inline_data=SimpleNamespace(data=data))]))


   def tool_call_msg(call_id: str = "c1", name: str = "next_line") -> SimpleNamespace:
       return SimpleNamespace(server_content=None, session_resumption_update=None, go_away=None,
                              tool_call=SimpleNamespace(function_calls=[SimpleNamespace(id=call_id, name=name)]))


   def in_tx(text: str) -> SimpleNamespace:
       return sc(input_transcription=SimpleNamespace(text=text))


   def out_tx(text: str) -> SimpleNamespace:
       return sc(output_transcription=SimpleNamespace(text=text))


   def turn_complete() -> SimpleNamespace:
       return sc(turn_complete=True)


   def interrupted() -> SimpleNamespace:
       return sc(interrupted=True)


   def resumption(handle: str) -> SimpleNamespace:
       return SimpleNamespace(server_content=None, tool_call=None, go_away=None,
                              session_resumption_update=SimpleNamespace(resumable=True, new_handle=handle))


   class FakeLiveSession:
       """In-memory stand-in for the google-genai live session."""

       def __init__(self) -> None:
           self.incoming: asyncio.Queue[Any] = asyncio.Queue()
           self.sent_audio: list[bytes] = []
           self.sent_text: list[str] = []
           self.sent_tool_responses: list[Any] = []
           self.configs: list[dict[str, Any]] = []

       async def send_realtime_input(self, *, audio: Any) -> None:
           self.sent_audio.append(audio.data)

       async def send_client_content(self, *, turns: Any, turn_complete: bool = True) -> None:
           self.sent_text.append(turns[0].parts[0].text)

       async def send_tool_response(self, *, function_responses: list[Any]) -> None:
           self.sent_tool_responses.extend(function_responses)

       async def receive(self) -> AsyncIterator[Any]:
           while True:
               msg = await self.incoming.get()
               if msg is None:
                   return
               yield msg

       async def push(self, *msgs: Any) -> None:
           for m in msgs:
               await self.incoming.put(m)
           await settle()

       async def end(self) -> None:
           await self.incoming.put(None)


   def fake_connect(session: FakeLiveSession):
       @asynccontextmanager
       async def connect(config: dict[str, Any]) -> AsyncIterator[FakeLiveSession]:
           session.configs.append(config)
           yield session
       return connect


   async def settle(n: int = 25) -> None:
       for _ in range(n):
           await asyncio.sleep(0)
   ```

## Files to Modify

| File | Action | Description |
|------|--------|-------------|
| `backend/app/live/session.py` | Create | `build_config`, `LiveBridge`, gate, metrics, reconnect |
| `backend/app/main.py` | Modify | Logger level for `app.live` |
| `backend/tests/fakes/__init__.py` | Create | empty |
| `backend/tests/fakes/live.py` | Create | `FakeLiveSession`, message builders |
| `backend/tests/test_live_session.py` | Create | Gate, relay, interrupted, resumption, fidelity tests |
| `DECISIONS.md` | Modify | Ack is held until the tool call rather than streamed |

## Tests

### File: `backend/tests/test_live_session.py`

```python
import asyncio
from typing import Any

import pytest

from app.call import Call, InactivityClock, InputTranscript, LiveError, ToolCall, TurnComplete
from app.config import Settings
from app.live.session import ACK_MAX_BYTES, REPROMPT_TEXT, SILENT_TEXT, LiveBridge, build_config
from tests.fakes.live import (FakeLiveSession, audio_msg, fake_connect, in_tx, interrupted, out_tx,
                              resumption, settle, tool_call_msg, turn_complete)


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    for k, v in {"GOOGLE_CLOUD_PROJECT": "p", "GOOGLE_CLOUD_LOCATION": "us-central1", "LM_MODEL": "flash",
                 "SUPABASE_URL": "http://x", "SUPABASE_SERVICE_KEY": "k", "SUPABASE_JWT_SECRET": "s"}.items():
        monkeypatch.setenv(k, v)
    return Settings()


class Harness:
    def __init__(self, settings: Settings) -> None:
        self.call = Call("i1", "u1", InactivityClock(60, 120))
        self.session = FakeLiveSession()
        self.t = 100.0
        self.bridge = LiveBridge(self.call, settings, connect=fake_connect(self.session), now=lambda: self.t)
        self.task: asyncio.Task[None] | None = None

    async def start(self) -> "Harness":
        self.task = asyncio.create_task(self.bridge.run())
        await asyncio.wait_for(self.bridge.connected.wait(), 1)
        return self

    async def stop(self) -> None:
        await self.session.end()
        assert self.task is not None
        await asyncio.wait_for(self.task, 1)

    def client_items(self) -> list[Any]:
        out: list[Any] = []
        while not self.call.to_client.empty():
            out.append(self.call.to_client.get_nowait())
        return out

    def inbox_items(self) -> list[Any]:
        out: list[Any] = []
        while not self.call.inbox.empty():
            out.append(self.call.inbox.get_nowait())
        return out


@pytest.fixture
async def h(settings: Settings) -> Any:
    harness = await Harness(settings).start()
    yield harness
    if harness.task and not harness.task.done():
        await harness.stop()


def test_build_config_matches_document(settings: Settings) -> None:
    cfg = build_config(settings)
    assert cfg["response_modalities"] == ["AUDIO"]
    assert cfg["input_audio_transcription"] == {} and cfg["output_audio_transcription"] == {}
    assert cfg["session_resumption"] == {}
    assert cfg["context_window_compression"] == {"sliding_window": {}}
    vad = cfg["realtime_input_config"]["automatic_activity_detection"]
    assert vad == {"end_of_speech_sensitivity": "END_SENSITIVITY_LOW", "silence_duration_ms": 2000,
                   "prefix_padding_ms": 300}
    assert cfg["tools"][0]["function_declarations"][0]["behavior"] == "NON_BLOCKING"
    assert "next_line" in cfg["system_instruction"]
    assert build_config(settings, "h-1")["session_resumption"] == {"handle": "h-1"}


async def test_mic_audio_is_sent_and_buffered(h: Harness) -> None:
    await h.call.to_live.put(b"\x00\x01" * 100)
    await settle()
    assert h.session.sent_audio == [b"\x00\x01" * 100]
    assert h.call.peek_answer() == b"\x00\x01" * 100
    await h.call.to_live.put(b"\x02\x03")
    await settle()
    assert h.call.peek_answer().endswith(b"\x02\x03")      # bridge never clears the buffer


async def test_off_script_turn_audio_dropped_and_reprompted(h: Harness) -> None:
    """Simulate a turn with audio and no tool call."""
    await h.session.push(audio_msg(1.5), turn_complete())
    assert h.client_items() == []                             # nothing reached the browser
    assert h.session.sent_text == [REPROMPT_TEXT]
    assert h.bridge.off_script_turns == 1
    assert h.bridge.turn_log[-1]["off_script"] is True
    inbox = h.inbox_items()
    assert isinstance(inbox[-1], TurnComplete)


async def test_ack_under_two_seconds_passes_once_tool_is_called(h: Harness) -> None:
    await h.session.push(audio_msg(1.0))
    assert h.client_items() == []                             # held, not yet forwarded
    await h.session.push(tool_call_msg("c1"))
    items = h.client_items()
    assert len(items) == 1 and len(items[0]) == 48_000         # the 1 s ack, flushed on the call
    inbox = h.inbox_items()
    assert isinstance(inbox[0], ToolCall) and inbox[0].id == "c1" and inbox[0].nudge is False
    await h.session.push(audio_msg(0.5), turn_complete())
    assert h.client_items() == [b"\x01" * 24_000]             # post-call audio streams straight through
    assert h.bridge.off_script_turns == 0
    assert h.session.sent_text == []


async def test_pre_tool_audio_over_two_seconds_is_dropped(h: Harness) -> None:
    await h.session.push(audio_msg(1.5), audio_msg(1.0))       # 2.5 s > ACK_MAX_BYTES
    await h.session.push(tool_call_msg("c1"))
    assert h.client_items() == []                             # whole pre-call stretch dropped
    await h.session.push(audio_msg(0.25), turn_complete())
    assert h.client_items() == [b"\x01" * 12_000]
    assert ACK_MAX_BYTES == 96_000


async def test_interrupted_flushes_browser_and_ends_turn(h: Harness) -> None:
    await h.session.push(tool_call_msg("c1"), audio_msg(0.5), out_tx("Tell me about"), interrupted())
    items = h.client_items()
    assert items[0] == b"\x01" * 24_000
    assert items[1] == {"event": "interrupted"}
    inbox = h.inbox_items()
    assert isinstance(inbox[-1], TurnComplete) and inbox[-1].output_transcript == "Tell me about"
    assert h.bridge.turn_log[-1]["interrupted"] is True
    assert h.bridge.off_script_turns == 0                      # tool was called; not off-script


async def test_input_transcription_is_forwarded_with_time(h: Harness) -> None:
    h.t = 200.0
    await h.session.push(in_tx("I would use a token bucket"))
    ev = h.inbox_items()[0]
    assert isinstance(ev, InputTranscript) and ev.text.startswith("I would") and ev.at == 200.0


async def test_turn_metrics_and_fidelity(h: Harness) -> None:
    h.t = 10.0
    await h.session.push(in_tx("done"))
    h.t = 10.4
    await h.session.push(tool_call_msg("c1"))
    h.t = 11.2
    await h.bridge.send_tool_response("c1", "Okay. How would you design a rate limiter?", False)
    await h.session.push(audio_msg(0.5), out_tx("Okay, how would you design a rate limiter?"), turn_complete())
    entry = h.bridge.turn_log[-1]
    assert entry["eos_to_tool_ms"] == pytest.approx(400, abs=1)
    assert entry["brain_ms"] == pytest.approx(800, abs=1)
    assert entry["fidelity"] > 0.9
    assert h.session.sent_tool_responses[0].response == {"say": "Okay. How would you design a rate limiter?", "end": False}


async def test_low_fidelity_is_recorded(h: Harness) -> None:
    await h.session.push(tool_call_msg("c1"))
    await h.bridge.send_tool_response("c1", "Describe your rate limiter design.", False)
    await h.session.push(audio_msg(0.1), out_tx("Sure, here is the answer to that question for you."), turn_complete())
    assert h.bridge.turn_log[-1]["fidelity"] < 0.8


async def test_nudge_flag_rides_on_next_tool_call(h: Harness) -> None:
    await h.bridge.send_text(SILENT_TEXT)
    assert h.session.sent_text == [SILENT_TEXT]
    await h.session.push(tool_call_msg("c9"))
    ev = h.inbox_items()[0]
    assert isinstance(ev, ToolCall) and ev.nudge is True
    await h.session.push(turn_complete(), tool_call_msg("c10"))
    assert [e for e in h.inbox_items() if isinstance(e, ToolCall)][0].nudge is False


async def test_resumption_handle_stored_and_used_on_reconnect(settings: Settings) -> None:
    session = FakeLiveSession()
    call = Call("i1", "u1", InactivityClock(60, 120))
    calls = {"n": 0}
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def flaky_connect(config: dict[str, Any]):
        session.configs.append(config)
        calls["n"] += 1
        if calls["n"] == 1:
            yield session
            raise ConnectionError("dropped")                   # after the first session ends
        yield session

    bridge = LiveBridge(call, settings, connect=flaky_connect, now=lambda: 0.0)
    task = asyncio.create_task(bridge.run())
    await asyncio.wait_for(bridge.connected.wait(), 1)
    await session.push(resumption("handle-42"))
    assert bridge.resume_handle == "handle-42"
    await session.end()                                       # first receive loop ends → ConnectionError
    await asyncio.sleep(0.7)
    assert session.configs[-1]["session_resumption"] == {"handle": "handle-42"}
    await session.end()
    await asyncio.wait_for(task, 1)


async def test_connection_failure_without_handle_reports_live_error(settings: Settings) -> None:
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def bad_connect(config: dict[str, Any]):
        raise ConnectionError("no")
        yield  # pragma: no cover

    call = Call("i1", "u1", InactivityClock(60, 120))
    bridge = LiveBridge(call, settings, connect=bad_connect)
    await asyncio.wait_for(bridge.run(), 1)
    ev = call.inbox.get_nowait()
    assert isinstance(ev, LiveError)
```

## Logging

All bridge logging goes through `get_logger("live")` with the per-turn line pinned in IMPLEMENTATION_PLAN.md › Logging (`turn=N eos→tool_call=…ms ack=… off_script=… fidelity=…`), plus `DEBUG` lines for every Live server message type received (`serverContent`, `toolCall`, `interrupted`, transcription chunks with their arrival offsets) and every audio chunk size forwarded or dropped by the gate.

## Acceptance Criteria

- [ ] `build_config` reproduces the document's Live config verbatim (VAD values, transcriptions, resumption, compression, NON_BLOCKING tool, system instruction)
- [ ] Mic audio is sent with `send_realtime_input` as `audio/pcm;rate=16000` and appended to `call.answer_buffer`; the bridge never clears the buffer
- [ ] Output gate: audio before a `next_line` call is held ≤ 2 s and flushed on the call; > 2 s is dropped; a turn with audio and no call is discarded, counted, logged, and answered with `Call next_line now.`
- [ ] `interrupted` sends `{event:"interrupted"}` and ends the turn with the partial output transcript
- [ ] `ToolCall(id, nudge)` arrives on `call.inbox`; `send_tool_response` sends `{say,end}` with `WHEN_IDLE`
- [ ] Session resumption handle is stored and used on reconnect; failure without a handle yields `LiveError`
- [ ] Per-turn log line and `turn_log` entry carry eos→tool ms, brain ms, off-script total and fidelity ratio
- [ ] `DECISIONS.md` records the held-ack gate choice
- [ ] All tests passing (`make test`)
- [ ] No type errors (`cd backend && mypy app` or `ruff check`)
- [ ] Per-turn metrics and gate decisions are logged with the `[live]` prefix
