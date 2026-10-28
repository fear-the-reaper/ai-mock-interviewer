"""AMI-29 / e2e BUGS.md #5: an acknowledgement turn is not the line.

Live may say "Thank you." while the Brain decides (non-blocking `next_line`). That turn's end must
not move the interviewer to LISTENING, start the inactivity clock or commit the decision; only the
turn that carries the Brain's line does. Also: Flow's acknowledgement stays within four words.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any

import pytest

from app.brain import Brain, InterviewLoop, NextLine
from app.call import (
    Call,
    InactivityClock,
    PlaybackDone,
    SpeechStarted,
    ToolCall,
    TurnComplete,
)
from app.lm.flow import ACK_MAX_WORDS, enforce_ack_limit
from app.models import FlowOutput, load_bank, load_rubric
from app.rtc import OUT_SAMPLES, LiveOutTrack
from tests.fakes.live import audio_msg, out_tx, tool_call_msg, turn_complete
from tests.fakes.ws import FakeBridge
from tests.test_interview_loop import FakeBrain, settle
from tests.test_live_session import Harness, settings  # noqa: F401  (fixture)
from tests.test_rtc import Clock

LINE = "Thanks. What specific actions did you take when the billing API fell over on launch day?"


def _complete(items: list[Any]) -> list[TurnComplete]:
    """Turns that forwarded audio (the silent tool-call turn is left out)."""
    return [i for i in items if isinstance(i, TurnComplete) and i.spoke]


def _started(items: list[Any]) -> list[SpeechStarted]:
    return [i for i in items if isinstance(i, SpeechStarted)]


@pytest.fixture
async def h(settings: Any) -> Any:  # noqa: F811
    harness = await Harness(settings).start()
    yield harness
    if harness.task and not harness.task.done():
        await harness.stop()


# ---- bridge ------------------------------------------------------------------------------------


async def test_held_ack_turn_is_not_the_line(h: Harness) -> None:
    """dev-aa68d15c turns 16-17: "Thank you." held before next_line, released, turn ends; the
    line is sent afterwards and spoken in the next turn."""
    await h.session.push(audio_msg(0.8), tool_call_msg("c1"), out_tx("Thank you."), turn_complete())
    ack = _complete(h.inbox_items())
    assert [t.delivered for t in ack] == [False] and ack[0].spoke
    assert h.call.state == "thinking"  # the acknowledgement did not move it to SAYING
    assert h.bridge.turn_log[-1]["fidelity"] is None  # an acknowledgement is not the line
    await h.bridge.send_tool_response("c1", LINE, False)
    await h.session.push(audio_msg(1.0), out_tx(LINE), turn_complete())
    items = h.inbox_items()
    assert len(_started(items)) == 1
    line = _complete(items)
    assert [t.delivered for t in line] == [True]
    assert h.bridge.turn_log[-1]["fidelity"] == 1.0
    assert h.bridge.off_script_turns == 0
    assert h.state_events() == ["thinking", "saying"]


async def test_ack_audio_after_the_line_was_sent_is_still_the_ack(h: Harness) -> None:
    """The Brain answers while Live is still saying "Thank you.": the rest of that turn is the
    acknowledgement, and the line comes in the next turn."""
    await h.session.push(tool_call_msg("c1"), audio_msg(0.4))
    await h.bridge.send_tool_response("c1", LINE, False)
    await h.session.push(audio_msg(0.4), out_tx("Thank you."), turn_complete())
    items = h.inbox_items()
    assert not _started(items)
    assert [t.delivered for t in _complete(items)] == [False]
    assert h.call.state == "thinking"
    await h.session.push(audio_msg(1.0), out_tx(LINE), turn_complete())  # carried approval
    items = h.inbox_items()
    assert len(_started(items)) == 1 and [t.delivered for t in _complete(items)] == [True]
    assert h.bridge.off_script_turns == 0


async def test_line_after_ack_in_the_same_turn_matched_by_transcript(h: Harness) -> None:
    await h.session.push(tool_call_msg("c1"), audio_msg(0.4))
    await h.bridge.send_tool_response("c1", LINE, False)
    await h.session.push(audio_msg(2.0), out_tx("Thank you. " + LINE), turn_complete())
    done = _complete(h.inbox_items())
    assert [t.delivered for t in done] == [True]
    assert h.bridge.turn_log[-1]["fidelity"] is not None


async def test_fresh_turn_ack_after_the_line_keeps_the_line_due(h: Harness, caplog: Any) -> None:
    await h.session.push(tool_call_msg("c1"), turn_complete())
    await h.bridge.send_tool_response("c1", LINE, False)
    with caplog.at_level(logging.INFO):
        await h.session.push(audio_msg(0.5), out_tx("Thank you."), turn_complete())
    # AMI-31: the transcript gate classifies it before any delivery (was: reclassified at end)
    assert any("leading acknowledgement" in r.message for r in caplog.records)
    assert [t.delivered for t in _complete(h.inbox_items())] == [False]
    assert h.call.state == "thinking"  # back from the false start: the line is still due
    await h.session.push(audio_msg(1.0), out_tx(LINE), turn_complete())  # still approved
    assert [t.delivered for t in _complete(h.inbox_items())] == [True]
    assert h.bridge.off_script_turns == 0


async def test_empty_say_ack_unchanged(h: Harness) -> None:
    """A cough: the Brain says nothing, Live may still say "Okay."; no line is due."""
    await h.session.push(tool_call_msg("c1"), turn_complete())
    await h.bridge.send_tool_response("c1", "", False)
    await h.session.push(audio_msg(0.3), out_tx("Okay."), turn_complete())
    items = h.inbox_items()
    assert not _started(items) and [t.delivered for t in _complete(items)] == [False]
    assert h.bridge.off_script_turns == 0 and h.bridge.turn_log[-1]["fidelity"] is None


async def test_rtc_markers_carry_their_turn_in_order(settings: Any) -> None:  # noqa: F811
    harness = await Harness(settings).start()
    harness.call.audio_transport = "rtc"
    try:
        await harness.session.push(audio_msg(0.04), tool_call_msg("c1"), turn_complete())
        ack_turn = harness.bridge.turn_log[-1]["turn"]
        await harness.bridge.send_tool_response("c1", LINE, False)
        await harness.session.push(audio_msg(0.04), out_tx(LINE), turn_complete())
        line_turn = harness.bridge.turn_log[-1]["turn"]
        markers = []
        q = harness.call.audio_out
        while not q.empty():
            item = q.get_nowait()
            if not isinstance(item, bytes):
                markers.append(item)
        assert markers == [ack_turn, line_turn]
        # the out-track reports PlaybackDone(turn) per marker, in order
        call = Call("i2", "u2", InactivityClock(60, 120))
        call.audio_transport = "rtc"
        clk = Clock()
        track = LiveOutTrack(call, sleep=clk.sleep, now=clk.now)
        await call.put_audio(b"\x01\x00" * OUT_SAMPLES)
        await call.end_audio_turn(ack_turn)
        await call.put_audio(b"\x01\x00" * OUT_SAMPLES)
        await call.end_audio_turn(line_turn)
        for _ in range(4):
            await track.recv()
        for _ in range(10):
            await asyncio.sleep(0)
        done = []
        while not call.inbox.empty():
            done.append(call.inbox.get_nowait())
        assert [d.turn for d in done if isinstance(d, PlaybackDone)] == [ack_turn, line_turn]
    finally:
        await harness.stop()


# ---- loop --------------------------------------------------------------------------------------

WARN, CANCEL = 0.3, 0.6


class DeliveryBridge(FakeBridge):
    reports_delivery = True


class DeferBrain(FakeBrain):
    """Has a pending decision after next_line, like the real Brain with defer_commit."""

    defer_commit = False

    def __init__(self, script: list[NextLine] | None = None) -> None:
        super().__init__(script)
        self.committed = 0
        self.has_pending_decision = False

    async def next_line(self, *a: Any, **k: Any) -> NextLine:
        nl = await super().next_line(*a, **k)
        self.has_pending_decision = bool(nl.say) and not k.get("nudge")
        return nl

    def commit_pending(self) -> None:
        self.committed += 1
        self.has_pending_decision = False

    def discard_pending(self, why: str) -> None:
        self.has_pending_decision = False


class L:
    def __init__(self, brain: FakeBrain | None = None) -> None:
        self.call = Call("i1", "u1", InactivityClock(WARN, CANCEL))
        self.bridge = DeliveryBridge(self.call)
        self.brain = brain or FakeBrain()
        self.loop = InterviewLoop(self.call, self.bridge, self.brain)
        self.task = asyncio.create_task(self.loop.run())

    async def start(self) -> L:
        self.bridge.connected.set()
        await settle()
        return self

    async def push(self, *evs: Any) -> None:
        for e in evs:
            await self.call.inbox.put(e)
        await settle()

    def states(self) -> list[str]:
        out = []
        while not self.call.to_client.empty():
            e = self.call.to_client.get_nowait()
            if isinstance(e, dict) and e.get("event") == "state":
                out.append(e["state"])
        return out

    async def stop(self) -> None:
        self.task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await self.task


@pytest.fixture
async def lp() -> Any:
    loop = await L(DeferBrain()).start()
    yield loop
    if not loop.task.done():
        await loop.stop()


async def test_loop_ack_turn_end_keeps_thinking_and_clock_stopped(lp: L) -> None:
    await lp.push(ToolCall("c1"))  # greeting decided, line pending
    lp.states()
    await lp.push(
        TurnComplete("Thank you.", spoke=True, turn=0, spoke_s=0.8, delivered=False),
        PlaybackDone(turn=0),  # rtc: the acknowledgement finished playing
    )
    assert lp.call.state == "thinking"
    assert not lp.call.clock.running and lp.states() == []  # no state event, no clock
    assert lp.brain.committed == 0 and lp.brain.asked == []  # not committed, not the asked text
    await asyncio.sleep(WARN + 0.1)
    assert lp.task.done() is False  # no nudge path: clock never started
    await lp.push(SpeechStarted(turn=1))
    assert lp.brain.committed == 1
    await lp.push(TurnComplete("Hi. Q1?", spoke=True, turn=1, spoke_s=2.0, delivered=True))
    assert not lp.call.clock.running  # the line is still playing
    await lp.push(PlaybackDone(turn=1))
    assert lp.call.state == "listening" and lp.call.clock.running
    assert lp.brain.asked == ["Hi. Q1?"]


async def test_loop_stale_ack_marker_after_the_line_turn_is_ignored(lp: L) -> None:
    await lp.push(ToolCall("c1"))
    await lp.push(
        TurnComplete("Thank you.", spoke=True, turn=0, delivered=False),
        SpeechStarted(turn=1),
        TurnComplete("Hi. Q1?", spoke=True, turn=1, delivered=True),
        PlaybackDone(turn=0),  # the ack's marker fired late, while the line is playing
    )
    assert not lp.call.clock.running and lp.call.state != "listening"
    await lp.push(PlaybackDone(turn=1))
    assert lp.call.clock.running and lp.call.state == "listening"


async def test_loop_client_playback_done_before_the_line_is_ignored(lp: L) -> None:
    """WebSocket audio: the client's playback_done after the acknowledgement is not the line's."""
    await lp.push(ToolCall("c1"))
    await lp.push(TurnComplete("Thank you.", spoke=True, turn=0, delivered=False), PlaybackDone())
    assert not lp.call.clock.running
    await lp.push(SpeechStarted(turn=1), PlaybackDone())  # mid-line drain: deferred
    assert not lp.call.clock.running
    await lp.push(TurnComplete("Hi. Q1?", spoke=True, turn=1, delivered=True))
    assert lp.call.clock.running and lp.call.state == "listening"


async def test_loop_line_turn_end_without_speech_started_commits(lp: L) -> None:
    await lp.push(ToolCall("c1"))
    await lp.push(TurnComplete("Thank you.", spoke=True, turn=0, delivered=False))
    assert lp.brain.committed == 0
    await lp.push(TurnComplete("Hi. Q1?", spoke=True, turn=1, delivered=True))
    assert lp.brain.committed == 1


async def test_loop_empty_say_path_unchanged() -> None:
    brain = FakeBrain([NextLine("Hi. Q1?"), NextLine(""), NextLine("Bye.", end=True)])
    lp = await L(brain).start()
    try:
        await lp.push(ToolCall("c1"))
        await lp.push(
            SpeechStarted(turn=1),
            TurnComplete("Hi. Q1?", spoke=True, turn=1, delivered=True),
            PlaybackDone(turn=1),
        )
        assert lp.call.clock.running
        await lp.push(ToolCall("c2"))  # a cough: empty say
        assert lp.call.state == "listening" and lp.call.clock.running
        await lp.push(
            TurnComplete("Okay.", spoke=True, turn=2, delivered=False), PlaybackDone(turn=2)
        )
        assert lp.call.state == "listening" and lp.call.clock.running
    finally:
        await lp.stop()


# ---- Flow acknowledgement limit ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("say", "line", "note"),
    [
        (
            "Thanks for sharing that background. Thinking about the migration, tell me about a "
            "challenge you faced.",
            "Thanks. Thinking about the migration, tell me about a challenge you faced.",
            "trimmed",
        ),
        (
            "Thank you for that detailed answer. Why are you interested in this role?",
            "Thank you. Why are you interested in this role?",
            "trimmed",
        ),
        ("Got it. Describe a time you disagreed.", "Got it. Describe a time you disagreed.", None),
        (
            "You mentioned the cloud migration earlier. What was the hardest part?",
            "You mentioned the cloud migration earlier. What was the hardest part?",
            None,
        ),
        (
            "Thanks for sharing all of that with me, so what was the hardest part?",
            "Thanks for sharing all of that with me, so what was the hardest part?",
            "fused",
        ),
        ("Why this role, and what next?", "Why this role, and what next?", None),
    ],
)
def test_enforce_ack_limit(say: str, line: str, note: str | None) -> None:
    assert enforce_ack_limit(say) == (line, note)
    if note == "trimmed":
        assert len(line.split(".")[0].split()) <= ACK_MAX_WORDS


SAMPLES = Path(__file__).resolve().parents[1] / "samples"


def test_brain_line_for_trims_flow_ack_and_warns_on_fused(caplog: Any) -> None:
    b = Brain(load_bank(SAMPLES / "bank.json"), load_rubric(SAMPLES / "rubric.json"))
    nxt = b.bank.questions[1]
    nl = b._line_for(
        nxt, "move_on", "", FlowOutput(say="Thanks so much for that answer. " + nxt.text)
    )
    assert nl.say == "Thanks. " + nxt.text
    with caplog.at_level(logging.WARNING):
        fused = "Thank you so much for that, " + nxt.text
        assert b._line_for(nxt, "move_on", "", FlowOutput(say=fused)).say == fused
    assert any("part of the question sentence" in r.message for r in caplog.records)
