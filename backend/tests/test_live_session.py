import asyncio
from typing import Any

import pytest

from app.call import (
    Call,
    InactivityClock,
    InputTranscript,
    LiveError,
    MicActivity,
    ToolCall,
    TurnComplete,
    pcm16_rms,
)
from app.config import Settings
from app.live.session import ACK_MAX_BYTES, REPROMPT_TEXT, SILENT_TEXT, LiveBridge, build_config
from tests.fakes.live import (
    FakeLiveSession,
    audio_msg,
    fake_connect,
    in_tx,
    interrupted,
    out_tx,
    resumption,
    settle,
    tool_call_msg,
    turn_complete,
)


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    for k, v in {
        "GOOGLE_CLOUD_PROJECT": "p",
        "GOOGLE_CLOUD_LOCATION": "us-central1",
        "LM_MODEL": "flash",
        "SUPABASE_URL": "http://x",
        "SUPABASE_SERVICE_KEY": "k",
        "SUPABASE_JWT_SECRET": "s",
    }.items():
        monkeypatch.setenv(k, v)
    return Settings()


class Harness:
    def __init__(self, settings: Settings) -> None:
        self.call = Call("i1", "u1", InactivityClock(60, 120))
        self.session = FakeLiveSession()
        self.t = 100.0
        self.bridge = LiveBridge(
            self.call, settings, connect=fake_connect(self.session), now=lambda: self.t
        )
        self.task: asyncio.Task[None] | None = None

    async def start(self) -> "Harness":
        self.task = asyncio.create_task(self.bridge.run())
        await asyncio.wait_for(self.bridge.connected.wait(), 1)
        return self

    async def stop(self) -> None:
        await self.session.end()
        assert self.task is not None
        await asyncio.wait_for(self.task, 1)

    def client_items(self, *, include_state: bool = False) -> list[Any]:
        """Items queued for the browser; `state` events are filtered unless asked for."""
        out: list[Any] = []
        while not self.call.to_client.empty():
            item = self.call.to_client.get_nowait()
            if not include_state and isinstance(item, dict) and item.get("event") == "state":
                continue
            out.append(item)
        return out

    def state_events(self) -> list[str]:
        return [
            i["state"]
            for i in self.client_items(include_state=True)
            if isinstance(i, dict) and i.get("event") == "state"
        ]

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
    assert vad == {
        "end_of_speech_sensitivity": "END_SENSITIVITY_LOW",
        "silence_duration_ms": 2000,
        "prefix_padding_ms": 300,
    }
    assert cfg["tools"][0]["function_declarations"][0]["behavior"] == "NON_BLOCKING"
    assert "next_line" in cfg["system_instruction"]
    assert build_config(settings, "h-1")["session_resumption"] == {"handle": "h-1"}


async def test_mic_audio_is_sent_and_buffered(h: Harness) -> None:
    await h.bridge.send_text("Begin.")
    await h.call.to_live.put(b"\x00\x01" * 100)
    await settle()
    assert h.session.sent_audio == [b"\x00\x01" * 100]
    assert h.call.peek_answer() == b"\x00\x01" * 100
    await h.call.to_live.put(b"\x02\x03")
    await settle()
    assert h.call.peek_answer().endswith(b"\x02\x03")  # bridge never clears the buffer


async def test_off_script_turn_audio_dropped_and_reprompted(h: Harness) -> None:
    """Simulate a turn with audio and no tool call."""
    await h.session.push(audio_msg(1.5), turn_complete())
    assert h.client_items() == []  # nothing reached the browser
    assert h.session.sent_text == [REPROMPT_TEXT]
    assert h.bridge.off_script_turns == 1
    assert h.bridge.turn_log[-1]["off_script"] is True
    inbox = h.inbox_items()
    assert isinstance(inbox[-1], TurnComplete)


async def test_ack_under_two_seconds_passes_once_tool_is_called(h: Harness) -> None:
    await h.session.push(audio_msg(1.0))
    assert h.client_items() == []  # held, not yet forwarded
    await h.session.push(tool_call_msg("c1"))
    items = h.client_items()
    assert len(items) == 1 and len(items[0]) == 48_000  # the 1 s ack, flushed on the call
    inbox = h.inbox_items()
    assert isinstance(inbox[0], ToolCall) and inbox[0].id == "c1" and inbox[0].nudge is False
    await h.session.push(audio_msg(0.5), turn_complete())
    assert h.client_items() == [b"\x01" * 24_000]  # post-call audio streams straight through
    assert h.bridge.off_script_turns == 0
    assert h.session.sent_text == []


async def test_pre_tool_audio_over_two_seconds_is_dropped(h: Harness) -> None:
    await h.session.push(audio_msg(1.5), audio_msg(1.0))  # 2.5 s > ACK_MAX_BYTES
    await h.session.push(tool_call_msg("c1"))
    assert h.client_items() == []  # whole pre-call stretch dropped
    await h.session.push(audio_msg(0.25), turn_complete())
    assert h.client_items() == [b"\x01" * 12_000]
    assert ACK_MAX_BYTES == 96_000


async def test_interrupted_flushes_browser_and_ends_turn(h: Harness) -> None:
    await h.session.push(
        tool_call_msg("c1"), audio_msg(0.5), out_tx("Tell me about"), interrupted()
    )
    items = h.client_items()
    assert items[0] == b"\x01" * 24_000
    assert items[1] == {"event": "interrupted"}
    inbox = h.inbox_items()
    assert isinstance(inbox[-1], TurnComplete) and inbox[-1].output_transcript == "Tell me about"
    assert h.bridge.turn_log[-1]["interrupted"] is True
    assert h.bridge.off_script_turns == 0  # tool was called; not off-script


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
    await h.session.push(
        audio_msg(0.5), out_tx("Okay, how would you design a rate limiter?"), turn_complete()
    )
    entry = h.bridge.turn_log[-1]
    assert entry["eos_to_tool_ms"] == pytest.approx(400, abs=1)
    assert entry["brain_ms"] == pytest.approx(800, abs=1)
    assert entry["fidelity"] > 0.9
    assert h.session.sent_tool_responses[0].response == {
        "say": "Okay. How would you design a rate limiter?",
        "end": False,
    }


async def test_low_fidelity_is_recorded(h: Harness) -> None:
    await h.session.push(tool_call_msg("c1"))
    await h.bridge.send_tool_response("c1", "Describe your rate limiter design.", False)
    await h.session.push(
        out_tx("Describe your "),  # Live's first chunk comes with the first audio (AMI-31)
        audio_msg(0.1),
        out_tx("approach to caching in a distributed system instead."),
        turn_complete(),
    )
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
            raise ConnectionError("dropped")  # after the first session ends
        yield session

    bridge = LiveBridge(call, settings, connect=flaky_connect, now=lambda: 0.0)
    task = asyncio.create_task(bridge.run())
    await asyncio.wait_for(bridge.connected.wait(), 1)
    await session.push(resumption("handle-42"))
    assert bridge.resume_handle == "handle-42"
    await session.end()  # first receive loop ends → ConnectionError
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


async def test_receive_continues_after_turn_complete(h: Harness) -> None:
    """Regression: the SDK's receive() generator ends on every turn_complete; the bridge must
    re-enter it instead of treating that as the end of the session (first real run hung up on
    Live one millisecond after the greeting's tool response)."""
    await h.session.push(tool_call_msg("c1"), turn_complete())
    assert h.bridge.connected.is_set() and h.task is not None and not h.task.done()
    await h.bridge.send_tool_response("c1", "Hello.", False)
    await h.session.push(audio_msg(0.1), turn_complete())
    await h.session.push(tool_call_msg("c2"), turn_complete())
    assert [e.id for e in h.inbox_items() if isinstance(e, ToolCall)] == ["c1", "c2"]
    assert not h.task.done()


async def test_approval_carries_into_the_turn_that_speaks_the_line(h: Harness) -> None:
    """Real Live sends toolCall + turn_complete together, then speaks the result in the next
    turn. That audio is approved: forwarded, fidelity-checked, not off-script (second real run
    dropped it all and re-prompted 54 times in a minute)."""
    h.t = 10.0
    await h.session.push(tool_call_msg("c1"), turn_complete())  # one batch from Live
    assert h.client_items() == []
    h.t = 10.8
    await h.bridge.send_tool_response("c1", "Hi, I'll be your interviewer today.", False)
    await h.session.push(out_tx("Hi, I'll be "), audio_msg(1.0), out_tx("your interviewer today."))
    assert h.client_items() == [b"\x01" * 48_000]  # streamed straight through, no hold
    await h.session.push(audio_msg(2.5), turn_complete())  # well over the 2 s ack cap
    assert h.client_items() == [b"\x01" * 120_000]
    assert h.session.sent_text == []  # no "Call next_line now."
    assert h.bridge.off_script_turns == 0
    spoken = h.bridge.turn_log[-1]
    assert spoken["turn"] == 1 and spoken["off_script"] is False
    assert spoken["fidelity"] is not None and spoken["fidelity"] > 0.95
    assert spoken["brain_ms"] == pytest.approx(800)
    assert spoken["forwarded_bytes"] == 168_000
    # approval was consumed: a following turn with audio and no call is still off-script
    await h.session.push(audio_msg(0.5), turn_complete())
    assert h.client_items() == []
    assert h.bridge.off_script_turns == 1 and h.session.sent_text == [REPROMPT_TEXT]


async def test_off_script_reprompt_is_sent_once_per_candidate_turn(h: Harness) -> None:
    await h.session.push(audio_msg(0.5), turn_complete())
    await h.session.push(audio_msg(0.5), turn_complete())
    assert h.session.sent_text == [REPROMPT_TEXT]  # not twice
    assert h.bridge.off_script_turns == 2 and h.client_items() == []
    await h.session.push(in_tx("okay"))  # the candidate spoke: budget resets
    await h.session.push(audio_msg(0.5), turn_complete())
    assert h.session.sent_text == [REPROMPT_TEXT, REPROMPT_TEXT]


async def test_carried_approval_cleared_by_candidate_speech_and_interruption(h: Harness) -> None:
    await h.session.push(tool_call_msg("c1"), turn_complete())
    await h.bridge.send_tool_response("c1", "", False)  # nothing to say: Live stays silent
    await h.session.push(in_tx("so I would"))  # candidate answers; approval must not linger
    await h.session.push(audio_msg(0.5), turn_complete())  # Live talks without calling
    assert h.client_items() == [] and h.bridge.off_script_turns == 1
    await h.session.push(tool_call_msg("c2"), turn_complete())
    await h.bridge.send_tool_response("c2", "Next question?", False)
    await h.session.push(out_tx("Next "), audio_msg(0.5), interrupted())  # candidate cut in
    assert h.client_items() == [b"\x01" * 24_000, {"event": "interrupted"}]
    await h.session.push(audio_msg(0.5), turn_complete())  # no call after the interruption
    assert h.client_items() == [] and h.bridge.off_script_turns == 2


async def test_speaking_state_thinking_then_saying_with_client_events(h: Harness) -> None:
    """Bridge-owned state: LISTENING→THINKING on next_line, THINKING→SAYING on the first
    approved audio; each transition is mirrored to the client as {event:"state"}."""
    assert h.call.state == "listening"
    await h.session.push(tool_call_msg("c1"), turn_complete())
    assert h.call.state == "thinking" and h.state_events() == ["thinking"]
    await h.bridge.send_tool_response("c1", "Hi. Q1?", False)
    await h.session.push(out_tx("Hi. "), audio_msg(0.5))
    assert h.call.state == "saying" and h.state_events() == ["saying"]
    await h.session.push(turn_complete())
    tc = [e for e in h.inbox_items() if isinstance(e, TurnComplete)][-1]
    assert tc.spoke and tc.spoke_s == pytest.approx(0.5, abs=0.01) and tc.turn == 1
    assert h.call.state == "saying"  # LISTENING only once the browser reports playback_done


async def test_interruption_returns_state_to_listening(h: Harness) -> None:
    await h.session.push(tool_call_msg("c1"), turn_complete())
    await h.bridge.send_tool_response("c1", "Hi. Q1?", False)
    await h.session.push(out_tx("Hi. "), audio_msg(0.5))
    assert h.call.state == "saying"
    await h.session.push(interrupted())
    assert h.call.state == "listening" and h.state_events()[-1] == "listening"


async def test_mic_while_saying_warns_once(h: Harness, caplog: Any) -> None:
    import logging

    await h.bridge.send_text("Begin.")
    await h.session.push(tool_call_msg("c1"), turn_complete())
    await h.bridge.send_tool_response("c1", "Hi. Q1?", False)
    await h.session.push(out_tx("Hi. "), audio_msg(0.5))
    assert h.call.state == "saying"
    with caplog.at_level(logging.WARNING, logger="app.live"):
        for _ in range(60):  # 60 × 640 B = 1.2 s of mic audio while SAYING
            h.call.mic_received(640)
            await h.call.to_live.put(b"\x00" * 640)
        await settle()
    assert sum("possible echo" in r.message for r in caplog.records) == 1


async def test_mic_audio_before_begin_is_discarded(h: Harness, caplog: Any) -> None:
    """Audio queued while Live was still connecting is not part of any answer."""
    import logging

    with caplog.at_level(logging.INFO, logger="app.live"):
        await h.call.to_live.put(b"\x00" * 32000)  # 1 s before 'Begin.'
        await settle()
        assert h.session.sent_audio == [] and h.call.peek_answer() == b""
        await h.bridge.send_text("Begin.")
        await h.call.to_live.put(b"\x01" * 640)
        await settle()
    assert h.session.sent_audio == [b"\x01" * 640]
    assert h.call.peek_answer() == b"\x01" * 640
    assert any("discarded 1.0s of mic audio" in r.message for r in caplog.records)


async def test_answer_buffer_resets_when_interviewer_starts_speaking(h: Harness) -> None:
    """The answer is everything heard since Live's last turn began: audio before the line is
    dropped at the first forwarded byte, audio during SAYING (an interruption) is kept."""
    await h.bridge.send_text("Begin.")
    await h.call.to_live.put(b"\x00" * 32000)  # silence during the 25 s connect/greeting gap
    await settle()
    await h.session.push(tool_call_msg("c1"), turn_complete())
    await h.bridge.send_tool_response("c1", "Hi. Q1?", False)
    assert len(h.call.peek_answer()) == 32000  # still there while THINKING
    await h.session.push(out_tx("Hi. "), audio_msg(0.5))  # Live starts the line → reset
    assert h.call.state == "saying" and h.call.peek_answer() == b""
    await h.call.to_live.put(b"\x02" * 640)  # candidate talks over the interviewer
    await settle()
    await h.session.push(audio_msg(0.5))
    assert h.call.peek_answer() == b"\x02" * 640  # kept: speech that interrupts is included
    await h.session.push(turn_complete())
    assert h.call.peek_answer() == b"\x02" * 640


async def test_answer_buffer_is_capped(settings: Settings, caplog: Any) -> None:
    import logging

    settings.ANSWER_BUFFER_MAX_S = 1
    h = await Harness(settings).start()
    await h.bridge.send_text("Begin.")
    with caplog.at_level(logging.WARNING, logger="app.live"):
        for i in range(3):
            await h.call.to_live.put(bytes([i]) * 32000)
        await settle()
    assert len(h.call.peek_answer()) == 32000 and h.call.peek_answer()[0] == 2
    assert sum("answer buffer over" in r.message for r in caplog.records) == 1
    await h.stop()


async def test_tool_call_carries_prior_state(h: Harness) -> None:
    await h.bridge.send_text("Begin.")
    await h.session.push(tool_call_msg("c1"), turn_complete())
    ev = [e for e in h.inbox_items() if isinstance(e, ToolCall)][0]
    assert ev.state == "listening"
    await h.bridge.send_tool_response("c1", "Hi. Q1?", False)
    await h.session.push(tool_call_msg("c2"), turn_complete())  # Live asks again, unspoken
    ev2 = [e for e in h.inbox_items() if isinstance(e, ToolCall)][0]
    assert ev2.state == "thinking"


async def test_no_fidelity_warning_for_empty_say(h: Harness, caplog: Any) -> None:
    import logging

    await h.session.push(tool_call_msg("c1"), turn_complete())
    await h.bridge.send_tool_response("c1", "", False)
    with caplog.at_level(logging.WARNING, logger="app.live"):
        await h.session.push(audio_msg(0.3), out_tx("Okay."), turn_complete())
    assert not any(
        r.levelno >= logging.WARNING and r.message.startswith("fidelity") for r in caplog.records
    )
    assert h.bridge.turn_log[-1]["fidelity"] is None


async def test_close_code_during_our_close_is_not_an_error(h: Harness, caplog: Any) -> None:
    import logging

    h.bridge._closing.set()
    with caplog.at_level(logging.INFO, logger="app.live"):
        await h.session.push(RuntimeError("1000 None."))
        assert h.task is not None
        await asyncio.wait_for(h.task, 1)
    assert not any(isinstance(e, LiveError) for e in h.inbox_items())
    assert any("session closed by us" in r.message for r in caplog.records)
    assert not any(r.levelno >= logging.ERROR for r in caplog.records)


def test_blocking_fallback_config(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
    settings.NEXT_LINE_BLOCKING = True
    decl = build_config(settings)["tools"][0]["function_declarations"][0]
    assert "behavior" not in decl and decl["name"] == "next_line"


async def test_interrupted_turn_without_forwarded_audio_does_not_flush_browser(h: Harness) -> None:
    """dev-51eaf42a turn 11: Live spoke an unapproved repeat, the gate dropped it, Live was then
    interrupted; the `interrupted` event flushed the browser and clipped the previous line."""
    await h.session.push(tool_call_msg("c1"), turn_complete())
    await h.bridge.send_tool_response("c1", "Hi. Q1?", False)
    await h.session.push(audio_msg(1.0), turn_complete())  # spoken, approved
    assert h.client_items() == [b"\x01" * 48_000]
    await h.session.push(audio_msg(2.5), interrupted())  # off-script repeat, then interrupted
    items = h.client_items()
    assert {"event": "interrupted"} not in items and not any(isinstance(i, bytes) for i in items)
    assert h.bridge.turn_log[-1]["interrupted"] is True and h.bridge.off_script_turns == 1
    assert h.call.state == "saying"  # the browser is still playing the approved line


async def test_interrupted_turn_with_forwarded_audio_flushes_browser(h: Harness) -> None:
    await h.session.push(tool_call_msg("c1"), turn_complete())
    await h.bridge.send_tool_response("c1", "Hi. Q1?", False)
    await h.session.push(out_tx("Hi. "), audio_msg(1.0), interrupted())
    assert h.client_items() == [b"\x01" * 48_000, {"event": "interrupted"}]
    assert h.call.state == "listening"


async def test_approval_is_per_response_when_live_calls_during_saying(h: Harness) -> None:
    """A call that arrives while Live's line is being forwarded and gets a new non-empty
    response must have its spoken turn approved, although this turn already spoke."""
    await h.session.push(tool_call_msg("c1"), turn_complete())
    await h.bridge.send_tool_response("c1", "Hi. Q1?", False)
    await h.session.push(out_tx("Hi. "), audio_msg(1.0))  # speaking the greeting
    await h.session.push(tool_call_msg("c2"))  # candidate interrupted: Live asks mid-turn
    await h.bridge.send_tool_response("c2", "Sure. Q1 again?", False)
    await h.session.push(turn_complete())  # the greeting's turn ends
    h.client_items()
    await h.session.push(out_tx("Sure. "), audio_msg(1.5), turn_complete())  # the new line
    assert h.client_items() == [b"\x01" * 72_000]
    assert h.bridge.off_script_turns == 0 and h.session.sent_text == []
    assert h.bridge.turn_log[-1]["say"] == "Sure. Q1 again?"


async def test_duplicate_empty_response_keeps_fidelity_and_carries_no_text(h: Harness) -> None:
    await h.session.push(tool_call_msg("c1"), turn_complete())
    await h.bridge.send_tool_response("c1", "Hi. Q1?", False)
    await h.session.push(audio_msg(1.0), out_tx("Hi. Q1?"))
    await h.session.push(tool_call_msg("c2"))  # duplicate mid-line
    await h.bridge.send_tool_response("c2", "", False)  # the loop silences it
    await h.session.push(turn_complete())
    spoken = h.bridge.turn_log[-1]
    assert spoken["say"] == "Hi. Q1?" and spoken["fidelity"] == 1.0  # fidelity of the real line
    await h.session.push(audio_msg(0.3), out_tx("Okay."), turn_complete())  # Live's "Okay."
    assert h.bridge.turn_log[-1]["fidelity"] is None  # no fidelity check for the empty say
    assert h.bridge.off_script_turns == 0


async def test_implausibly_short_audio_warns(h: Harness, caplog: Any) -> None:
    """dev-51eaf42a turn 5: 1.7 s of audio for an 11-word line; the owner heard it cut off."""
    import logging

    await h.session.push(tool_call_msg("c1"), turn_complete())
    line = "Okay. How would you make a payment endpoint safe to retry?"
    await h.bridge.send_tool_response("c1", line, False)
    with caplog.at_level(logging.WARNING):
        await h.session.push(audio_msg(0.4), out_tx(line), turn_complete())
    assert any("implausibly short audio" in r.message for r in caplog.records)
    assert h.bridge.turn_log[-1]["forwarded_s"] == 0.4


async def test_response_to_first_audio_is_measured(h: Harness) -> None:
    h.t = 10.0
    await h.session.push(tool_call_msg("c1"), turn_complete())
    h.t = 10.5
    await h.bridge.send_tool_response("c1", "Hi. Q1?", False)
    h.t = 11.2
    await h.session.push(audio_msg(0.5), turn_complete())
    assert h.bridge.turn_log[-1]["response_to_audio_ms"] == pytest.approx(700)


# ---- mic energy keeps the inactivity clock honest (e2e bug 3) ---------------------------

LOUD = b"\x00\x40" * 320  # 20 ms of 16 kHz samples at 0x4000 → rms 0.5
QUIET = b"\x10\x00" * 320  # rms ≈ 0.0005, room noise


def test_pcm16_rms() -> None:
    assert pcm16_rms(b"") == 0.0
    assert abs(pcm16_rms(LOUD) - 0.5) < 1e-6
    assert pcm16_rms(QUIET) < 0.001


async def test_mic_energy_emits_rate_limited_mic_activity(h: Harness) -> None:
    await h.bridge.send_text("Begin.")
    h.inbox_items()
    await h.call.to_live.put(LOUD)
    await h.call.to_live.put(LOUD)  # same second: rate-limited
    await h.call.to_live.put(QUIET)  # below threshold: nothing
    await settle()
    acts = [e for e in h.inbox_items() if isinstance(e, MicActivity)]
    assert len(acts) == 1 and acts[0].rms > 0.4 and acts[0].at == h.t
    h.t += 1.1
    await h.call.to_live.put(LOUD)
    await settle()
    assert len([e for e in h.inbox_items() if isinstance(e, MicActivity)]) == 1


async def test_no_mic_activity_while_saying_or_before_begin(h: Harness) -> None:
    await h.call.to_live.put(LOUD)  # before 'Begin.': discarded entirely
    await settle()
    assert not [e for e in h.inbox_items() if isinstance(e, MicActivity)]
    await h.bridge.send_text("Begin.")
    h.call.state = "saying"  # the interviewer's own voice leaking back is not the candidate
    await h.call.to_live.put(LOUD)
    await settle()
    assert not [e for e in h.inbox_items() if isinstance(e, MicActivity)]


async def test_mic_energy_threshold_zero_disables(settings: Settings) -> None:
    settings.MIC_ENERGY_THRESHOLD = 0
    harness = await Harness(settings).start()
    await harness.bridge.send_text("Begin.")
    await harness.call.to_live.put(LOUD)
    await settle()
    assert not [e for e in harness.inbox_items() if isinstance(e, MicActivity)]
    await harness.stop()
