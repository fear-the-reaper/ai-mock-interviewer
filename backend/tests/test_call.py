import asyncio

import pytest

from app.call import Call, InactivityClock, ToolCall


class FakeTime:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t

    def advance(self, s: float) -> None:
        self.t += s


@pytest.fixture
def ft() -> FakeTime:
    return FakeTime()


@pytest.fixture
def clock(ft: FakeTime) -> InactivityClock:
    return InactivityClock(warn_s=60, cancel_s=120, now=ft)


def test_clock_not_running_until_started(clock: InactivityClock, ft: FakeTime) -> None:
    assert clock.time_left() is None
    assert clock.elapsed() == 0.0
    ft.advance(500)
    assert clock.elapsed() == 0.0


def test_start_then_warn_deadline(clock: InactivityClock, ft: FakeTime) -> None:
    clock.start()
    assert clock.time_left() == 60
    ft.advance(45)
    assert clock.time_left() == 15
    assert clock.elapsed() == 45


def test_pause_freezes_elapsed(clock: InactivityClock, ft: FakeTime) -> None:
    clock.start()
    ft.advance(20)
    clock.pause()
    ft.advance(100)  # Live speaking / next_line running: must not count
    assert clock.elapsed() == 20
    assert clock.time_left() is None
    clock.start()  # playback_done resumes
    ft.advance(10)
    assert clock.elapsed() == 30


def test_reset_on_transcript_goes_back_to_zero_and_keeps_running(
    clock: InactivityClock, ft: FakeTime
) -> None:
    clock.start()
    ft.advance(50)
    clock.reset()
    assert clock.elapsed() == 0.0
    assert clock.running
    ft.advance(5)
    assert clock.elapsed() == 5


def test_cancel_is_total_not_after_nudge(clock: InactivityClock, ft: FakeTime) -> None:
    clock.start()
    ft.advance(60)
    assert clock.time_left() == 0
    clock.nudged = True
    assert clock.time_left() == 60  # 120 total, not 60 + 120
    ft.advance(60)
    assert clock.time_left() == 0
    assert clock.seconds_to_cancel() == 0


def test_nudge_flag_cleared_by_reset(clock: InactivityClock, ft: FakeTime) -> None:
    clock.start()
    ft.advance(61)
    clock.nudged = True
    clock.reset()
    assert clock.nudged is False
    assert clock.time_left() == 60


def test_invalid_thresholds() -> None:
    with pytest.raises(ValueError):
        InactivityClock(warn_s=120, cancel_s=60)


def test_call_answer_buffer_snapshot_and_clear(ft: FakeTime) -> None:
    call = Call(interview_id="i1", user_id="u1", clock=InactivityClock(60, 120, ft))
    call.answer_buffer.extend(b"\x01\x02")
    snap = call.peek_answer()
    call.answer_buffer.extend(b"\x03")
    assert snap == b"\x01\x02"  # snapshot is a copy
    assert call.peek_answer() == b"\x01\x02\x03"
    call.clear_answer()
    assert call.peek_answer() == b""


async def test_call_queues_are_independent(ft: FakeTime) -> None:
    call = Call(interview_id="i1", user_id="u1", clock=InactivityClock(60, 120, ft))
    await call.inbox.put(ToolCall(id="c1"))
    await call.to_client.put({"event": "progress", "position": 1, "total": 5})
    await call.to_live.put(b"\x00\x00")
    ev = await asyncio.wait_for(call.inbox.get(), 1)
    assert isinstance(ev, ToolCall) and ev.id == "c1" and ev.nudge is False
    assert (await call.to_client.get())["event"] == "progress"
    assert await call.to_live.get() == b"\x00\x00"
