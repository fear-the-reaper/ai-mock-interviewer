Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md

# AMI-14: Brain wired into `next_line` + inactivity clock in a single loop (5 pts, blocked by: AMI-06, AMI-09, AMI-11)

**Agent:** backend-developer · **Wave:** 6 · **Risk:** High

## Summary

`InterviewLoop` (in `app/brain.py`, next to `Brain`) is the one task that owns every timer. It waits on `call.inbox` with a timeout equal to the time left on the inactivity clock, and handles each event:

| Event | Action |
|---|---|
| `ToolCall(id, nudge)` | pause clock → `brain.next_line(answer, nudge, words)` → `bridge.send_tool_response` → progress event; clear the answer buffer only if the answer had transcribed words; if `say == ""` (nothing to say) resume the clock, since no `playback_done` will come |
| `InputTranscript(text, at)` | count words, keep `(at, text)` for delivery metrics, **reset** clock |
| `TurnComplete(output_transcript)` | `brain.record_asked_text(...)` (what was actually heard) |
| `PlaybackDone` | if the closing line was just spoken → COMPLETE; else **start/resume** clock |
| timeout, not yet nudged | `inactivity_warning {seconds_left}` to the browser; `nudged = True`; send Live `[silent 60s]` (the bridge flags the next `ToolCall` with `nudge=True`, and the Brain returns "Take your time. Are you still there?") |
| timeout, already nudged | `CANCELLED` (120 s **total**) |
| `ClientEnd` / `SocketClosed` | `ABORTED` |
| `LiveError` | `FAILED` |

Ending: close the bridge; for `COMPLETE` set `ANALYZING`, `await brain.finish()` and hand the report to the persistence hooks; for every other status `await brain.abandon(status)` (saves whatever was graded); then queue `{event:"ended", status}`. The route (AMI-11) flushes it and closes the socket.

## Implementation Steps

1. **Brain additions** (in `backend/app/brain.py`; add any of these AMI-06 did not already provide)

   ```python
   class Brain:                      # as built in AMI-06; do not redefine it here
       @property
       def progress(self) -> tuple[int, int]: ...   # (position, total)

       async def next_line(self, answer_pcm: bytes, *, nudge: bool = False,
                           transcript_words: int | None = None,
                           timing: AnswerTiming | None = None) -> NextLine: ...
       def record_asked_text(self, text: str) -> None: ...
       async def finish(self, interview_id: str) -> Report: ...
       async def abandon(self, status: str) -> None:
           """Non-COMPLETE ending (AMI-06): wait (≤ GRADE_TIMEOUT_S) for grading tasks already running,
           call on_question_graded for each that lands, cancel the rest, run no analysis."""
   ```

   `AnswerTiming` and `TranscriptChunk(text, at)` come from `app/lm/grade.py` (AMI-05). The loop builds one `AnswerTiming` per question: `question_asked_at` = the clock time of the `PlaybackDone` that followed the question, `chunks` = every `InputTranscript` since then as `TranscriptChunk(text, at)`. The Brain derives time-to-first-word and words-per-minute from it (overview, "Delivery metrics").

2. **Persistence hooks protocol** — `backend/app/hooks.py`

   ```python
   from __future__ import annotations

   from typing import Protocol

   from app.models import QuestionResult, Report


   class Hooks(Protocol):
       async def on_status(self, interview_id: str, status: str, *, ended: bool = False) -> None: ...
       async def on_question_graded(self, interview_id: str, result: QuestionResult) -> None: ...
       async def on_report(self, report: Report) -> None: ...


   class NullHooks:
       async def on_status(self, interview_id: str, status: str, *, ended: bool = False) -> None: ...
       async def on_question_graded(self, interview_id: str, result: QuestionResult) -> None: ...
       async def on_report(self, report: Report) -> None: ...
   ```

   AMI-16 provides `DbHooks(db)`.

3. **The loop** — append to `backend/app/brain.py`

   ```python
   import asyncio
   import logging
   from typing import Any, Protocol

   from app.lm.grade import AnswerTiming, TranscriptChunk
   from app.call import (Call, ClientEnd, InputTranscript, LiveError, PlaybackDone, SocketClosed,
                         ToolCall, TurnComplete)
   from app.hooks import Hooks, NullHooks
   from app.live.session import BEGIN_TEXT, SILENT_TEXT

   log = logging.getLogger("app.brain")
   CONNECT_TIMEOUT_S = 20


   class BridgeLike(Protocol):
       connected: asyncio.Event
       async def send_text(self, text: str) -> None: ...
       async def send_tool_response(self, call_id: str, say: str, end: bool) -> None: ...
       async def close(self) -> None: ...


   class InterviewLoop:
       """One loop owns the clock. Nothing else sleeps or schedules timers."""

       def __init__(self, call: Call, bridge: BridgeLike, brain: Any, *, hooks: Hooks | None = None) -> None:
           self.call = call
           self.bridge = bridge
           self.brain = brain
           self.hooks: Hooks = hooks or NullHooks()
           self._words = 0
           self._chunks: list[TranscriptChunk] = []
           self._asked_at: float = 0.0
           self._ending = False
           if getattr(brain, "on_question_graded", None) is None:
               brain.on_question_graded = self._on_graded

       async def _on_graded(self, result: Any) -> None:
           await self.hooks.on_question_graded(self.call.interview_id, result)

       async def run(self) -> str:
           status = "FAILED"
           try:
               await asyncio.wait_for(self.bridge.connected.wait(), CONNECT_TIMEOUT_S)
               await self.bridge.send_text(BEGIN_TEXT)
               await self._progress()
               status = await self._main()
           except asyncio.CancelledError:
               status = "ABORTED"
               raise
           except Exception:
               log.exception("loop: interview %s failed", self.call.interview_id)
               status = "FAILED"
           finally:
               await self.bridge.close()
               status = await self._finish(status)
               await self.call.to_client.put({"event": "ended", "status": status})
           return status

       async def _main(self) -> str:
           clock = self.call.clock
           while True:
               try:
                   ev = await asyncio.wait_for(self.call.inbox.get(), clock.time_left())
               except TimeoutError:
                   if (r := await self._deadline()) is not None:
                       return r
                   continue
               if isinstance(ev, ToolCall):
                   await self._tool_call(ev)
               elif isinstance(ev, InputTranscript):
                   self._words += len(ev.text.split())
                   self._chunks.append(TranscriptChunk(text=ev.text, at=ev.at))
                   clock.reset()
               elif isinstance(ev, TurnComplete):
                   if ev.output_transcript:
                       self.brain.record_asked_text(ev.output_transcript)
               elif isinstance(ev, PlaybackDone):
                   self._asked_at = clock.now()
                   if self._ending:
                       return "COMPLETE"
                   clock.start()
               elif isinstance(ev, (ClientEnd, SocketClosed)):
                   return "ABORTED"
               elif isinstance(ev, LiveError):
                   return "FAILED"

       async def _tool_call(self, ev: ToolCall) -> None:
           clock = self.call.clock
           clock.pause()                                   # next_line running / Live about to speak
           words = self._words
           timing = AnswerTiming(question_asked_at=self._asked_at, chunks=list(self._chunks))
           nl = await self.brain.next_line(self.call.peek_answer(), nudge=ev.nudge,
                                           transcript_words=words, timing=timing)
           if words > 0:                                   # a real answer: consumed
               self.call.clear_answer()
               self._words, self._chunks = 0, []
           await self.bridge.send_tool_response(ev.id, nl.say, nl.end)
           if nl.end:
               self._ending = True
           elif nl.say == "" and clock.started:
               clock.start()                               # Live stays silent; keep counting
           await self._progress()

       async def _deadline(self) -> str | None:
           clock = self.call.clock
           if not clock.nudged:
               clock.nudged = True
               await self.call.to_client.put({"event": "inactivity_warning",
                                              "seconds_left": int(round(clock.seconds_to_cancel()))})
               await self.bridge.send_text(SILENT_TEXT)
               return None
           return "CANCELLED"

       async def _progress(self) -> None:
           position, total = self.brain.progress
           await self.call.to_client.put({"event": "progress", "position": position, "total": total})

       async def _finish(self, status: str) -> str:
           iid = self.call.interview_id
           try:
               if status == "COMPLETE":
                   await self.hooks.on_status(iid, "ANALYZING")
                   report = await self.brain.finish(iid)
                   await self.hooks.on_report(report)
               else:
                   await self.brain.abandon(status)
           except Exception:
               log.exception("loop: finishing %s failed", iid)
               status = "FAILED"
           await self.hooks.on_status(iid, status, ended=True)
           return status
   ```

4. **Wire the default factory** — `backend/app/routes/call.py` replace `_default_loop`:

   ```python
   def _default_loop(call, bridge, interview, settings):
       from app.brain import Brain, InterviewLoop
       from app.models import QuestionBank, Rubric
       bank = QuestionBank.model_validate(interview["bank_snapshot"])
       rubric = Rubric.model_validate(interview["rubric_snapshot"])
       return InterviewLoop(call, bridge, Brain(bank, rubric))      # AMI-16 adds hooks=DbHooks(db)
   ```

5. **Extend the test fake** — `backend/tests/fakes/ws.py::FakeBridge` gains:

   ```python
       self.sent_text: list[str] = []
       self.tool_responses: list[tuple[str, str, bool]] = []

       async def send_text(self, text: str) -> None:
           self.sent_text.append(text)

       async def send_tool_response(self, call_id: str, say: str, end: bool) -> None:
           self.tool_responses.append((call_id, say, end))
   ```

6. **Env override for e2e** — nothing to code: `INACTIVITY_WARN_S` / `INACTIVITY_CANCEL_S` already flow from `Settings` into the `InactivityClock` built in AMI-11. Make sure `Settings` types them as `float` so `INACTIVITY_WARN_S=5` and `=2.5` both work.

## Files to Modify

| File | Action | Description |
|------|--------|-------------|
| `backend/app/brain.py` | Modify | add `InterviewLoop` (Brain API itself is AMI-06's: `progress`, `next_line(..., timing=)`, `abandon`) |
| `backend/app/hooks.py` | Create | `Hooks` protocol, `NullHooks` |
| `backend/app/routes/call.py` | Modify | real `_default_loop` |
| `backend/app/config.py` | Modify | `INACTIVITY_*` as `float` |
| `backend/tests/fakes/ws.py` | Modify | `FakeBridge.send_text` / `send_tool_response` |
| `backend/tests/test_interview_loop.py` | Create | Clock-rule and end-flow tests |

## Tests

### File: `backend/tests/test_interview_loop.py`

```python
import asyncio
from typing import Any

import pytest

from app.brain import InterviewLoop, NextLine
from app.call import (Call, ClientEnd, InactivityClock, InputTranscript, LiveError, PlaybackDone,
                      ToolCall, TurnComplete)
from tests.fakes.ws import FakeBridge

WARN, CANCEL = 0.3, 0.6          # seconds; the loop reads them from the clock, not from env


class FakeBrain:
    progress = (1, 3)

    def __init__(self, script: list[NextLine] | None = None) -> None:
        self.script = script or [NextLine("Hi. Q1?"), NextLine("Thanks. Q2?"), NextLine("Bye.", end=True)]
        self.calls: list[dict[str, Any]] = []
        self.asked: list[str] = []
        self.finished = False
        self.abandoned: str | None = None
        self.gate: asyncio.Event | None = None
        self.on_question_graded = None

    async def next_line(self, answer: bytes, *, nudge: bool = False, transcript_words: int | None = None,
                        timing: Any = None) -> NextLine:
        self.calls.append({"answer": answer, "nudge": nudge, "words": transcript_words,
                           "chunks": list(timing.chunks) if timing else []})
        if self.gate is not None:
            await self.gate.wait()
        if nudge:
            return NextLine("Take your time. Are you still there?")
        if transcript_words == 0 and self.calls[-1] is not self.calls[0]:
            return NextLine("")
        return self.script.pop(0)

    def record_asked_text(self, text: str) -> None:
        self.asked.append(text)

    async def finish(self, interview_id: str) -> dict[str, Any]:
        self.finished = True
        return {"interview_id": interview_id, "overall_score": 3.5}

    async def abandon(self, status: str) -> None:
        self.abandoned = status


class RecordingHooks:
    def __init__(self) -> None:
        self.statuses: list[tuple[str, bool]] = []
        self.reports: list[Any] = []

    async def on_status(self, interview_id: str, status: str, *, ended: bool = False) -> None:
        self.statuses.append((status, ended))

    async def on_question_graded(self, interview_id: str, result: Any) -> None: ...

    async def on_report(self, report: Any) -> None:
        self.reports.append(report)


class H:
    def __init__(self, brain: FakeBrain | None = None) -> None:
        self.call = Call("i1", "u1", InactivityClock(WARN, CANCEL))
        self.bridge = FakeBridge(self.call)
        self.brain = brain or FakeBrain()
        self.hooks = RecordingHooks()
        self.loop = InterviewLoop(self.call, self.bridge, self.brain, hooks=self.hooks)
        self.task = asyncio.create_task(self.loop.run())

    async def started(self) -> "H":
        self.bridge.connected.set()
        await settle()
        assert self.bridge.sent_text[0] == "Begin."
        return self

    async def push(self, *evs: Any) -> None:
        for e in evs:
            await self.call.inbox.put(e)
        await settle()

    def events(self) -> list[Any]:
        out: list[Any] = []
        while not self.call.to_client.empty():
            out.append(self.call.to_client.get_nowait())
        return out

    async def result(self) -> str:
        return await asyncio.wait_for(self.task, 2)


async def settle(n: int = 30) -> None:
    for _ in range(n):
        await asyncio.sleep(0)


@pytest.fixture
async def h() -> Any:
    harness = await H().started()
    yield harness
    if not harness.task.done():
        await harness.push(ClientEnd())
        await harness.result()


async def test_begin_then_greeting_via_tool_call(h: H) -> None:
    assert h.events()[0] == {"event": "progress", "position": 1, "total": 3}
    await h.push(ToolCall("c1"))
    assert h.bridge.tool_responses == [("c1", "Hi. Q1?", False)]
    assert h.brain.calls[0]["nudge"] is False
    assert h.call.clock.time_left() is None                       # paused until playback_done


async def test_nudge_at_warn_and_cancel_at_total(h: H) -> None:
    await h.push(PlaybackDone())                                  # clock starts
    await asyncio.sleep(WARN + 0.1)
    evs = h.events()
    warn = [e for e in evs if e.get("event") == "inactivity_warning"]
    assert len(warn) == 1 and 0 < warn[0]["seconds_left"] <= CANCEL
    assert h.bridge.sent_text[-1] == "[silent 60s]"
    assert not h.task.done()
    await h.push(ToolCall("c2", nudge=True))                      # Live reacted to the nudge
    assert h.brain.calls[-1]["nudge"] is True
    assert h.bridge.tool_responses[-1][1] == "Take your time. Are you still there?"
    await asyncio.sleep(0.25)                                     # paused: Live is speaking
    assert not h.task.done()
    await h.push(PlaybackDone())                                  # resumes with ~0.3 s left
    assert await h.result() == "CANCELLED"
    assert h.events()[-1] == {"event": "ended", "status": "CANCELLED"}
    assert h.brain.abandoned == "CANCELLED"
    assert h.hooks.statuses[-1] == ("CANCELLED", True)
    assert h.bridge.closed


async def test_transcript_resets_clock(h: H) -> None:
    await h.push(PlaybackDone())
    await asyncio.sleep(0.2)
    await h.push(InputTranscript("so I would", at=1.0))
    await asyncio.sleep(0.2)                                      # 0.4 s wall, 0.2 s since reset
    assert all(e.get("event") != "inactivity_warning" for e in h.events())
    assert h.call.clock.elapsed() < WARN


async def test_clock_paused_while_next_line_runs() -> None:
    brain = FakeBrain()
    brain.gate = asyncio.Event()
    h = await H(brain).started()
    await h.push(PlaybackDone())
    await asyncio.sleep(0.1)
    await h.push(InputTranscript("answer", at=2.0), ToolCall("c1"))   # next_line now blocks
    await asyncio.sleep(WARN + 0.2)
    assert all(e.get("event") != "inactivity_warning" for e in h.events())
    brain.gate.set()
    await settle()
    assert h.bridge.tool_responses[-1][1] == "Hi. Q1?"
    await h.push(ClientEnd())
    assert await h.result() == "ABORTED"


async def test_empty_say_keeps_buffer_and_resumes_clock(h: H) -> None:
    await h.push(ToolCall("c1"))                                  # greeting
    await h.push(PlaybackDone())
    h.call.answer_buffer.extend(b"cough")
    await h.push(ToolCall("c2"))                                  # no transcribed words
    assert h.brain.calls[-1]["words"] == 0
    assert h.bridge.tool_responses[-1] == ("c2", "", False)
    assert h.call.peek_answer() == b"cough"                        # buffer keeps growing
    assert h.call.clock.running                                   # no playback_done will come
    await h.push(InputTranscript("real answer here", at=3.0))
    h.call.answer_buffer.extend(b"+speech")
    await h.push(ToolCall("c3"))
    assert h.brain.calls[-1]["words"] == 3
    assert h.brain.calls[-1]["chunks"] == [(3.0, "real answer here")]
    assert h.brain.calls[-1]["answer"] == b"cough+speech"
    assert h.call.peek_answer() == b""                             # consumed
    assert h.bridge.tool_responses[-1][1] == "Thanks. Q2?"


async def test_asked_text_recorded_from_output_transcript(h: H) -> None:
    await h.push(TurnComplete(output_transcript="Hi, how would you design a rate limiter?"))
    assert h.brain.asked == ["Hi, how would you design a rate limiter?"]
    await h.push(TurnComplete(output_transcript=""))
    assert len(h.brain.asked) == 1


async def test_end_flow_complete() -> None:
    brain = FakeBrain(script=[NextLine("That's all my questions.", end=True)])
    h = await H(brain).started()
    await h.push(ToolCall("c1"))
    assert h.bridge.tool_responses[-1][2] is True
    await h.push(PlaybackDone())                                  # closing line finished playing
    assert await h.result() == "COMPLETE"
    assert h.bridge.closed and brain.finished and brain.abandoned is None
    assert h.hooks.statuses == [("ANALYZING", False), ("COMPLETE", True)]
    assert h.hooks.reports[0]["interview_id"] == "i1"
    assert h.events()[-1] == {"event": "ended", "status": "COMPLETE"}


async def test_socket_closed_aborts_and_saves_partial(h: H) -> None:
    from app.call import SocketClosed
    await h.push(SocketClosed())
    assert await h.result() == "ABORTED"
    assert h.brain.abandoned == "ABORTED"


async def test_live_error_fails(h: H) -> None:
    await h.push(LiveError(RuntimeError("boom")))
    assert await h.result() == "FAILED"
    assert h.events()[-1] == {"event": "ended", "status": "FAILED"}


async def test_finish_failure_reports_failed() -> None:
    class BadBrain(FakeBrain):
        async def finish(self, interview_id: str) -> Any:
            raise RuntimeError("analysis down")

    brain = BadBrain(script=[NextLine("Bye.", end=True)])
    h = await H(brain).started()
    await h.push(ToolCall("c1"), PlaybackDone())
    assert await h.result() == "FAILED"
    assert h.hooks.statuses[-1] == ("FAILED", True)
```

## Acceptance Criteria

- [ ] One loop owns the clock: no other task sleeps or schedules timers
- [ ] Clock rules match the Inactivity table: start on `playback_done`, pause during `next_line`/speech, reset on non-empty transcript, nudge at `INACTIVITY_WARN_S` with `nudge=True` and `[silent 60s]`, `CANCELLED` at `INACTIVITY_CANCEL_S` total
- [ ] `inactivity_warning {seconds_left}` and `progress {position,total}` events emitted
- [ ] Answer buffer cleared only when the answer had transcribed words; empty `say` resumes the clock
- [ ] Asked text recorded from Live's output transcript
- [ ] End flow: close bridge → `ANALYZING` → `finish()` → report hook → `ended COMPLETE`; other endings call `abandon(status)` and save partial grades
- [ ] `routes/call.py` default factory builds a real `Brain` + `InterviewLoop`
- [ ] All tests passing (`make test`)
- [ ] No type errors (`cd backend && mypy app` or `ruff check`)
