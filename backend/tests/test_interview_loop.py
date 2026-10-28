import asyncio
from typing import Any

import pytest

from app.brain import InterviewLoop, NextLine
from app.call import (
    Call,
    ClientEnd,
    InactivityClock,
    InputTranscript,
    LiveError,
    MicActivity,
    PlaybackDone,
    ToolCall,
    TurnComplete,
)
from tests.fakes.ws import FakeBridge

WARN, CANCEL = 0.3, 0.6  # seconds; the loop reads them from the clock, not from env


class FakeBrain:
    progress = (1, 3)

    def __init__(self, script: list[NextLine] | None = None) -> None:
        self.script = script or [
            NextLine("Hi. Q1?"),
            NextLine("Thanks. Q2?"),
            NextLine("Bye.", end=True),
        ]
        self.calls: list[dict[str, Any]] = []
        self.asked: list[str] = []
        self.finished = False
        self.abandoned: str | None = None
        self.gate: asyncio.Event | None = None
        self.on_question_graded = None

    async def next_line(
        self,
        answer: bytes,
        *,
        nudge: bool = False,
        transcript_words: int | None = None,
        timing: Any = None,
    ) -> NextLine:
        self.calls.append(
            {
                "answer": answer,
                "nudge": nudge,
                "words": transcript_words,
                "chunks": [(c.at, c.text) for c in timing.chunks] if timing else [],
            }
        )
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
    assert h.call.clock.time_left() is None  # paused until playback_done


async def test_nudge_at_warn_and_cancel_at_total(h: H) -> None:
    await h.push(PlaybackDone())  # clock starts
    await asyncio.sleep(WARN + 0.1)
    evs = h.events()
    warn = [e for e in evs if e.get("event") == "inactivity_warning"]
    assert len(warn) == 1 and 0 < warn[0]["seconds_left"] <= CANCEL
    assert h.bridge.sent_text[-1] == "[silent 60s]"
    assert not h.task.done()
    await h.push(ToolCall("c2", nudge=True))  # Live reacted to the nudge
    assert h.brain.calls[-1]["nudge"] is True
    assert h.bridge.tool_responses[-1][1] == "Take your time. Are you still there?"
    await asyncio.sleep(0.25)  # paused: Live is speaking
    assert not h.task.done()
    await h.push(TurnComplete(spoke=True), PlaybackDone())  # resumes with ~0.3 s left
    assert await h.result() == "CANCELLED"
    # Manager task E: an early end sends `ended` at once, before the timings block.
    assert {"event": "ended", "status": "CANCELLED"} in h.events()
    assert h.brain.abandoned == "CANCELLED"
    assert h.hooks.statuses[-1] == ("CANCELLED", True)
    assert h.bridge.closed


async def test_transcript_resets_clock(h: H) -> None:
    await h.push(PlaybackDone())
    await asyncio.sleep(0.2)
    await h.push(InputTranscript("so I would", at=1.0))
    await asyncio.sleep(0.2)  # 0.4 s wall, 0.2 s since reset
    assert all(e.get("event") != "inactivity_warning" for e in h.events())
    assert h.call.clock.elapsed() < WARN


async def test_clock_paused_while_next_line_runs() -> None:
    brain = FakeBrain()
    brain.gate = asyncio.Event()
    h = await H(brain).started()
    await h.push(PlaybackDone())
    await asyncio.sleep(0.1)
    await h.push(InputTranscript("answer", at=2.0), ToolCall("c1"))  # next_line now blocks
    await asyncio.sleep(WARN + 0.2)
    assert all(e.get("event") != "inactivity_warning" for e in h.events())
    brain.gate.set()
    await settle()
    assert h.bridge.tool_responses[-1][1] == "Hi. Q1?"
    await h.push(ClientEnd())
    assert await h.result() == "ABORTED"


async def test_empty_say_keeps_buffer_and_resumes_clock(h: H) -> None:
    await h.push(ToolCall("c1"))  # greeting
    await h.push(TurnComplete(spoke=True), PlaybackDone())
    h.call.answer_buffer.extend(b"cough")
    await h.push(ToolCall("c2"))  # no transcribed words
    assert h.brain.calls[-1]["words"] == 0
    assert h.bridge.tool_responses[-1] == ("c2", "", False)
    assert h.call.peek_answer() == b"cough"  # buffer keeps growing
    assert h.call.clock.running  # no playback_done will come
    await h.push(InputTranscript("real answer here", at=3.0))
    h.call.answer_buffer.extend(b"+speech")
    await h.push(ToolCall("c3"))
    assert h.brain.calls[-1]["words"] == 3
    assert h.brain.calls[-1]["chunks"] == [(3.0, "real answer here")]
    assert h.brain.calls[-1]["answer"] == b"cough+speech"
    assert h.call.peek_answer() == b""  # consumed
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
    await h.push(TurnComplete(spoke=True), PlaybackDone())  # closing line finished playing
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
    assert {"event": "ended", "status": "FAILED"} in h.events()


async def test_finish_failure_reports_failed() -> None:
    class BadBrain(FakeBrain):
        async def finish(self, interview_id: str) -> Any:
            raise RuntimeError("analysis down")

    brain = BadBrain(script=[NextLine("Bye.", end=True)])
    h = await H(brain).started()
    await h.push(ToolCall("c1"), TurnComplete(spoke=True), PlaybackDone())
    assert await h.result() == "FAILED"
    assert h.hooks.statuses[-1] == ("FAILED", True)


async def test_early_playback_done_waits_for_spoken_turn_end(h: H) -> None:
    """Live's audio arrives in bursts, so the browser's queue drains mid-line and sends
    playback_done early; the clock must start only when the bridge ends the spoken turn."""
    await h.push(ToolCall("c1"))  # greeting: Live is about to speak
    await h.push(PlaybackDone())  # early: queue drained between bursts
    assert not h.call.clock.running and h.call.clock.time_left() is None
    await asyncio.sleep(WARN + 0.1)  # no nudge while the line is still playing
    assert all(e.get("event") != "inactivity_warning" for e in h.events())
    await h.push(TurnComplete(output_transcript="Hi. Q1?", spoke=True))
    assert h.call.clock.running  # deferred playback_done applied at turn end
    assert h.brain.asked == ["Hi. Q1?"]


async def test_duplicate_playback_done_ignored(h: H) -> None:
    await h.push(ToolCall("c1"))
    await h.push(TurnComplete(spoke=True), PlaybackDone())
    await asyncio.sleep(0.2)
    before = h.call.clock.elapsed()
    await h.push(PlaybackDone(), PlaybackDone())  # duplicates must not restart the clock
    assert h.call.clock.elapsed() >= before > 0.1


async def test_playback_done_in_normal_order_starts_clock(h: H) -> None:
    await h.push(ToolCall("c1"))
    await h.push(TurnComplete(spoke=True))
    assert not h.call.clock.running  # turn ended, browser still playing
    await h.push(PlaybackDone())
    assert h.call.clock.running
    await asyncio.sleep(WARN + 0.1)
    assert any(e.get("event") == "inactivity_warning" for e in h.events())


async def test_tool_call_turn_without_audio_does_not_consume_playback(h: H) -> None:
    await h.push(ToolCall("c1"))
    await h.push(PlaybackDone())  # early
    await h.push(TurnComplete(spoke=False))  # the tool-call turn itself, no audio
    assert not h.call.clock.running  # still waiting for the spoken turn
    await h.push(TurnComplete(spoke=True))
    assert h.call.clock.running


async def test_state_listening_once_playback_done_after_spoken_turn(h: H) -> None:
    """Loop-owned transition: SAYING→LISTENING when the spoken turn has ended and the browser
    reports playback_done; mirrored to the client as a `state` event."""
    await h.push(ToolCall("c1"))
    assert h.call.state == "thinking"
    h.call.set_state("saying", turn=1)  # the bridge does this on the first forwarded audio
    await h.push(TurnComplete(spoke=True, turn=1, spoke_s=4.2))
    assert h.call.state == "saying"
    await h.push(PlaybackDone())
    assert h.call.state == "listening"
    states = [e["state"] for e in h.events() if e.get("event") == "state"]
    assert states == ["thinking", "saying", "listening"]


async def test_empty_say_goes_straight_to_listening(h: H) -> None:
    await h.push(ToolCall("c1"))  # greeting
    await h.push(TurnComplete(spoke=True), PlaybackDone())
    h.call.answer_buffer.extend(b"cough")
    await h.push(ToolCall("c2"))  # no words → say ""
    assert h.bridge.tool_responses[-1][1] == "" and h.call.state == "listening"


def _says(events: list[Any]) -> list[tuple[str, str, bool]]:
    return [
        (e["kind"], e["text"], e["redelivered"])
        for e in events
        if isinstance(e, dict) and e.get("event") == "say"
    ]


async def test_say_event_on_every_tool_response(h: H) -> None:
    await h.push(ToolCall("c1"))
    assert _says(h.events()) == [("question", "Hi. Q1?", False)]  # FakeBrain lines have no kind


async def test_duplicate_next_line_while_thinking_gets_the_same_say(h: H) -> None:
    """AMI-31 (dev-a73adbe7): an empty say to a duplicate while THINKING was followed by Live
    voicing `<no speech detected>` instead of the line (4 of 16 recorded cases); the same say
    led to the line, spoken once (14 of 16). The duplicate is re-delivered at any age; the
    bridge's transcript gate drops a second rendering or a placeholder either way."""
    now = {"t": 100.0}
    h.call.clock._now = lambda: now["t"]  # control the loop's clock
    await h.push(ToolCall("c1", state="listening"))  # greeting
    assert h.bridge.tool_responses[-1] == ("c1", "Hi. Q1?", False)
    now["t"] = 100.5
    await h.push(ToolCall("c2", state="thinking"))  # Live asks again 0.5 s later
    assert h.bridge.tool_responses[-1] == ("c2", "Hi. Q1?", False)  # the same say, not ""
    assert h.call.state == "thinking"
    now["t"] = 102.0
    await h.push(ToolCall("c3", state="thinking"))  # 2 s and still not spoken: again
    assert h.bridge.tool_responses[-1] == ("c3", "Hi. Q1?", False)
    assert len(h.brain.calls) == 1  # the Brain was consulted once
    assert [(s[1], s[2]) for s in _says(h.events())] == [
        ("Hi. Q1?", False),
        ("Hi. Q1?", True),
        ("Hi. Q1?", True),
    ]
    assert h.loop.timings.duplicates_silenced == 0 and h.loop.timings.redeliveries == 2
    await h.push(TurnComplete(output_transcript="Hi. Q1?", spoke=True), PlaybackDone())
    await h.push(InputTranscript("my answer", at=1.0), ToolCall("c4", state="listening"))
    assert h.bridge.tool_responses[-1] == ("c4", "Thanks. Q2?", False)
    assert len(h.brain.calls) == 2


async def test_duplicate_next_line_while_saying_is_silenced_and_state_kept(h: H) -> None:
    """Turns 22–24 of dev-51eaf42a: Live called next_line mid-line; the re-delivered text was
    spoken again and dropped. Now: empty say, state stays SAYING, Brain not consulted."""
    await h.push(ToolCall("c1", state="listening"))
    h.call.set_state("saying", turn=1)
    h.events()
    await h.push(ToolCall("c2", state="saying"))  # echo / noise ended the turn, no words
    assert h.bridge.tool_responses[-1] == ("c2", "", False)
    assert len(h.brain.calls) == 1
    assert h.call.state == "saying"
    assert [e["state"] for e in h.events() if e.get("event") == "state"] == ["thinking", "saying"]
    assert h.loop.timings.duplicates_silenced == 1


async def test_next_line_while_saying_with_words_is_a_new_answer(h: H) -> None:
    await h.push(ToolCall("c1", state="listening"))
    await h.push(InputTranscript("wait, what?", at=1.0), ToolCall("c2", state="saying"))
    assert h.bridge.tool_responses[-1] == ("c2", "Thanks. Q2?", False)  # Brain consulted
    assert len(h.brain.calls) == 2 and h.brain.calls[-1]["words"] == 2


async def test_nudge_does_not_clear_pending_line(h: H) -> None:
    await h.push(ToolCall("c1", state="listening"))
    await h.push(ToolCall("c2", nudge=True, state="thinking"))
    assert h.bridge.tool_responses[-1][1] == "Take your time. Are you still there?"
    last = _says(h.events())[-1]
    assert last[1].startswith("Take") and last[2] is False
    base = h.call.clock.now()
    h.call.clock._now = lambda: base + 10_000.0  # long after the response
    await h.push(ToolCall("c3", state="thinking"))  # still pending: the greeting comes back
    assert h.bridge.tool_responses[-1] == ("c3", "Hi. Q1?", False)


def _event(events: list[Any], name: str) -> list[dict[str, Any]]:
    return [e for e in events if isinstance(e, dict) and e.get("event") == name]


async def test_timings_event_before_ended_and_files_written(tmp_path: Any) -> None:
    """Owner request: every interview leaves a log file, a timings summary and the report."""
    from app.interview_log import interview_log
    from app.log import setup_logging

    setup_logging("INFO")  # the per-interview file handler hangs off the root logger
    with interview_log("i-files") as ilog:
        assert ilog is not None
        hh = await H().started()
        hh.bridge.turn_log = [  # type: ignore[attr-defined]
            {"turn": 1, "eos_to_tool_ms": 300.0, "fidelity": 1.0, "response_to_audio_ms": 500.0}
        ]
        await hh.push(ToolCall("c1"), TurnComplete(spoke=True), PlaybackDone())
        await hh.push(InputTranscript("a", at=1.0), ToolCall("c2"))
        await hh.push(TurnComplete(spoke=True), PlaybackDone())
        await hh.push(InputTranscript("b", at=2.0), ToolCall("c3"))  # "Bye." end=True
        await hh.push(TurnComplete(spoke=True), PlaybackDone())
        assert await hh.result() == "COMPLETE"
        evs = hh.events()
        names = [e["event"] for e in evs if isinstance(e, dict)]
        assert names.index("timings") == names.index("ended") - 1
        tm = _event(evs, "timings")[0]
        assert tm["status"] == "COMPLETE" and tm["turns"] == 1
        assert tm["eos_to_tool_ms"]["avg"] == 300 and tm["response_to_audio_ms"]["avg"] == 500
        assert tm["log_file"] == str(ilog.path)
    import json

    assert ilog.summary_path.exists() and ilog.report_path.exists()
    assert json.loads(ilog.summary_path.read_text())["interview_id"] == "i1"  # the Call's id
    assert json.loads(ilog.report_path.read_text())["overall_score"] == 3.5
    text = ilog.path.read_text()
    assert "[brain] loop interview=i1" in text and "timings interview=i1" in text


# ---- e2e bug 3: long answers and a nudge Live never spoke --------------------------------


async def test_long_answer_with_mic_energy_is_never_nudged(h: H) -> None:
    await h.push(PlaybackDone())  # question heard: clock running (warn 0.3 s, cancel 0.6 s)
    for _ in range(9):  # 0.9 s of talking, longer than warn and cancel, no transcript yet
        await asyncio.sleep(0.1)
        await h.push(MicActivity(at=h.call.clock.now(), rms=0.1))
    assert not _event(h.events(), "inactivity_warning")
    assert "[silent 60s]" not in h.bridge.sent_text
    assert not h.task.done()
    assert h.call.clock.elapsed() < WARN


async def _nudge_pending(h: H) -> None:
    """Greeting spoken and heard, then Live asked for the nudge and has not spoken it."""
    await h.push(ToolCall("c1", state="listening"))  # greeting
    await h.push(TurnComplete(spoke=True), PlaybackDone())
    await h.push(ToolCall("c2", nudge=True, state="thinking"))
    assert h.bridge.tool_responses[-1][1] == "Take your time. Are you still there?"
    assert h.loop._pending is not None and h.loop._pending.say.startswith("Take your time")


async def test_transcription_drops_an_unspoken_pending_nudge(h: H) -> None:
    await _nudge_pending(h)
    await h.push(InputTranscript("I would use a token bucket per key", at=1.0))
    assert h.loop._pending is None


async def test_answer_after_unspoken_nudge_is_judged_not_redelivered(h: H) -> None:
    await _nudge_pending(h)
    await h.push(InputTranscript("I would use a token bucket per key", at=1.0))
    base = h.call.clock.now()
    h.call.clock._now = lambda: base + 20.0  # long after the response
    await h.push(ToolCall("c3", state="thinking"))
    assert h.brain.calls[-1]["nudge"] is False and h.brain.calls[-1]["words"] == 8
    assert h.bridge.tool_responses[-1] == ("c3", "Thanks. Q2?", False)


async def test_nudge_pending_with_words_consults_brain_even_if_not_dropped(h: H) -> None:
    """Belt and braces: the transcript arrived while the nudge was being spoken (so it was not
    dropped), then Live calls next_line from THINKING; the answer still reaches the Brain."""
    await _nudge_pending(h)
    h.call.state = "saying"
    await h.push(InputTranscript("so I would shard the counters", at=1.0))
    assert h.loop._pending is not None  # not dropped while it was being spoken
    base = h.call.clock.now()
    h.call.clock._now = lambda: base + 20.0
    await h.push(ToolCall("c3", state="thinking"))
    assert h.brain.calls[-1]["nudge"] is False and h.brain.calls[-1]["words"] == 6
    assert h.bridge.tool_responses[-1] == ("c3", "Thanks. Q2?", False)
