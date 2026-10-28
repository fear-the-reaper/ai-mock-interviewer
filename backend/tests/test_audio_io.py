import threading

import numpy as np
import pytest

from app.models import QuestionBank
from scripts.audio_io import PlaybackBuffer, float_to_pcm16, pcm16_to_float
from scripts.stub_brain import StubBrain


def test_float_to_pcm16_roundtrip_and_clip() -> None:
    x = np.array([0.0, 0.5, -0.5, 2.0, -2.0], dtype=np.float32)
    raw = float_to_pcm16(x)
    assert len(raw) == 10
    back = pcm16_to_float(raw)
    assert back[0] == 0.0
    assert back[1] == pytest.approx(0.5, abs=1e-3)
    assert back[3] == pytest.approx(1.0, abs=1e-3)  # clipped
    assert back[4] == pytest.approx(-1.0, abs=1e-3)


def test_playback_buffer_zero_fills_and_flushes() -> None:
    b = PlaybackBuffer()
    b.append(b"\x01\x02\x03")
    assert b.read(2) == b"\x01\x02"
    assert b.read(4) == b"\x03\x00\x00\x00"  # underrun → silence, never raises
    assert len(b) == 0
    b.append(b"\xff" * 100)
    assert b.flush() == 100
    assert b.read(2) == b"\x00\x00"


def test_playback_buffer_is_thread_safe() -> None:
    b = PlaybackBuffer()

    def writer() -> None:
        for _ in range(1000):
            b.append(b"\x01" * 10)

    ts = [threading.Thread(target=writer) for _ in range(4)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert len(b) == 40_000


@pytest.fixture
def bank() -> QuestionBank:
    return QuestionBank.model_validate(
        {
            "title": "T",
            "greeting": "Hi.",
            "closing": "Bye.",
            "questions": [
                {"id": "a", "text": "Q A?", "key_points": ["x"]},
                {"id": "b", "text": "Q B?", "key_points": ["y"]},
            ],
        }
    )


async def test_stub_brain_walks_the_bank(bank: QuestionBank) -> None:
    s = StubBrain(bank)
    assert s.total == 2 and s.progress == (0, 2)
    first = await s.next_line()
    assert first.say == "Hi. Q A?" and first.end is False and s.position == 1
    second = await s.next_line(b"audio", nudge=False, transcript_words=3, timing=None)
    assert second.say == "Thanks. Q B?" and s.position == 2
    last = await s.next_line()
    assert last.say == "Bye." and last.end is True
    assert (await s.finish("x"))["stub"] is True


async def test_stub_brain_nudge_does_not_advance(bank: QuestionBank) -> None:
    s = StubBrain(bank)
    await s.next_line()
    n = await s.next_line(nudge=True)
    assert n.say == "Take your time. Are you still there?" and n.end is False
    assert (await s.next_line()).say == "Thanks. Q B?"


async def test_stub_brain_runs_through_the_interview_loop(bank: QuestionBank) -> None:
    """The --stub path uses the real InterviewLoop: Begin → greeting → ... → closing → COMPLETE."""
    import asyncio

    from app.brain import InterviewLoop
    from app.call import Call, InactivityClock, PlaybackDone, ToolCall, TurnComplete
    from tests.fakes.ws import FakeBridge

    call = Call("local", "local", InactivityClock(60, 120))
    bridge = FakeBridge(call)
    loop = InterviewLoop(call, bridge, StubBrain(bank))
    task = asyncio.create_task(loop.run())
    bridge.connected.set()
    for i in range(3):
        await call.inbox.put(ToolCall(f"c{i}"))
        for _ in range(20):
            await asyncio.sleep(0)
        await call.inbox.put(TurnComplete(spoke=True))  # Live finished the line
        await call.inbox.put(PlaybackDone())
    assert await asyncio.wait_for(task, 2) == "COMPLETE"
    assert [r[1] for r in bridge.tool_responses] == ["Hi. Q A?", "Thanks. Q B?", "Bye."]
    assert bridge.tool_responses[-1][2] is True
