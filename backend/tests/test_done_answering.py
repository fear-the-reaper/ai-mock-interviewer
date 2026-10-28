"""AMI-40 "Done answering": the client's `{event:"done_answering"}` ends the candidate's turn at
once (Live `send_realtime_input(audio_stream_end=True)`), after the mic audio already queued;
logged and counted in the summary. Fake Live session only."""

from __future__ import annotations

import json
from typing import Any

import pytest

from app.call import END_OF_ANSWER, EndOfAnswer
from app.timings import Timings
from tests.fakes.live import settle
from tests.test_live_session import Harness, settings  # noqa: F401  (fixture)


@pytest.fixture
async def h(settings: Any) -> Any:  # noqa: F811
    harness = await Harness(settings).start()
    yield harness
    if harness.task and not harness.task.done():
        await harness.stop()


def test_the_marker_is_empty_bytes_told_apart_by_identity() -> None:
    assert isinstance(END_OF_ANSWER, bytes) and len(END_OF_ANSWER) == 0
    assert type(END_OF_ANSWER) is EndOfAnswer
    assert not isinstance(b"\x00"[:0], EndOfAnswer)  # an ordinary empty chunk is not the marker


async def test_done_answering_ends_the_turn_after_the_queued_audio(h: Harness) -> None:
    order: list[str] = []
    real = h.session.send_realtime_input

    async def record(*, audio: Any = None, audio_stream_end: Any = None) -> None:
        order.append("end" if audio_stream_end else f"audio:{len(audio.data)}")
        await real(audio=audio, audio_stream_end=audio_stream_end)

    h.session.send_realtime_input = record  # type: ignore[method-assign]
    await h.bridge.send_text("Begin.")
    await h.call.to_live.put(b"\x01" * 640)
    await h.call.to_live.put(END_OF_ANSWER)
    await settle()
    assert order == ["audio:640", "end"]
    assert h.session.stream_ends == 1 and h.bridge.done_answering == 1
    assert h.call.peek_answer() == b"\x01" * 640  # the marker is not part of the answer


async def test_done_answering_before_begin_is_ignored(h: Harness) -> None:
    await h.call.to_live.put(END_OF_ANSWER)
    await settle()
    assert h.session.stream_ends == 0 and h.bridge.done_answering == 0


def test_summary_counts_done_answering() -> None:
    tm = Timings(done_answering=2)
    assert tm.summary()["done_answering"] == 2 and "done_answering=2" in tm.format_block()


class ScriptedSocket:
    """A WebSocket whose receive() sets the interviewer state, then returns the next frame."""

    def __init__(self, call: Any, script: list[tuple[str, dict[str, Any] | None]]) -> None:
        self.call, self.script = call, list(script)

    async def receive(self) -> dict[str, Any]:
        if not self.script:
            return {"type": "websocket.disconnect"}
        state, frame = self.script.pop(0)
        self.call.state = state
        return {"type": "websocket.receive", "text": json.dumps(frame)}


async def test_reader_forwards_done_answering_only_on_the_candidates_turn() -> None:
    from app.call import Call, InactivityClock
    from app.routes._session import _reader

    call = Call("i1", "u1", InactivityClock(60, 120))
    ws = ScriptedSocket(
        call,
        [
            ("thinking", {"event": "done_answering"}),  # the interviewer's turn: ignored
            ("saying", {"event": "done_answering"}),  # ignored
            ("listening", {"event": "done_answering"}),  # the candidate's turn: forwarded
        ],
    )
    await _reader(ws, call, {}, None)  # type: ignore[arg-type]
    queued = []
    while not call.to_live.empty():
        queued.append(call.to_live.get_nowait())
    assert len(queued) == 1 and queued[0] is END_OF_ANSWER
