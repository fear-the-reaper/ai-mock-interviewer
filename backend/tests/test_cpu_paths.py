"""AMI-59: the CPU cuts change no behaviour and lose no log information.

- Third-party loggers run at INFO unless the terminal shows DEBUG (their DEBUG records reached
  no output); `app.*` stays at DEBUG for the per-interview files.
- The per-20 ms DEBUG lines are folded into the per-second INFO lines, which carry what they had.
- pcm16_rms gives exactly the old value, and the bridge computes it once per chunk.
"""

from __future__ import annotations

import logging
import math
from array import array
from typing import Any

import pytest

from app.call import Call, InactivityClock, pcm16_rms
from app.log import setup_logging


@pytest.fixture
def restore_logging() -> Any:
    root = logging.getLogger()
    saved = (root.handlers[:], root.level, logging.getLogger("app").level)
    yield
    root.handlers[:], root.level = saved[0], saved[1]
    logging.getLogger("app").setLevel(saved[2])


def test_third_party_debug_is_off_unless_the_terminal_shows_debug(restore_logging: Any) -> None:
    setup_logging("INFO")
    assert not logging.getLogger("aiortc.rtcrtpsender").isEnabledFor(logging.DEBUG)
    assert not logging.getLogger("websockets.client").isEnabledFor(logging.DEBUG)
    assert logging.getLogger("aiortc").isEnabledFor(logging.INFO)  # INFO and up still flow
    assert logging.getLogger("app.rtc").isEnabledFor(logging.DEBUG)  # per-interview files
    setup_logging("DEBUG")
    assert logging.getLogger("aiortc.rtcrtpsender").isEnabledFor(logging.DEBUG)


def _old_rms(chunk: bytes) -> float:
    n = len(chunk) // 2
    if n == 0:
        return 0.0
    s = array("h")
    s.frombytes(chunk[: n * 2])
    return math.sqrt(sum(x * x for x in s) / n) / 32768.0


@pytest.mark.parametrize("chunk", [b"", b"\x01", b"\x00\x80" * 320, bytes(range(256)) * 5])
def test_pcm16_rms_is_unchanged(chunk: bytes) -> None:
    assert pcm16_rms(chunk) == _old_rms(chunk)


def _call() -> Call:
    return Call("i1", "u1", InactivityClock(60, 120))


def test_mic_line_carries_frame_sizes_and_every_state_seen() -> None:
    call = _call()
    lines = []
    for i in range(51):
        call.state = "saying" if i >= 30 else "listening"
        if line := call.mic_received(608 if i == 0 else 640):
            lines.append(line)
    assert lines == [
        "got the audio from FE: 51 frames, 32608 bytes (608-640 per frame) state=listening→saying"
    ]
    for _ in range(50):
        if line := call.mic_received(640):
            lines.append(line)
    assert lines[1] == "got the audio from FE: 50 frames, 32000 bytes (640 per frame) state=saying"


def test_live_line_carries_chunks_and_the_level() -> None:
    call = _call()
    call.answer_buffer.extend(b"\x00" * 32000)
    out = [call.live_sent(640, 0.1 if i < 25 else 0.3) for i in range(50)]
    line = [x for x in out if x][0]
    mean = math.sqrt((25 * 0.01 + 25 * 0.09) / 50)
    assert line == (
        f"process user audio: 1.0s → Live (50 chunks), buffer=1.0s state=listening "
        f"rms mean={mean:.3f} max=0.300"
    )
    assert call.live_chunks_since_log == 0 and call.live_rms_max_since_log == 0.0


def test_mic_activity_uses_a_given_rms_like_its_own() -> None:
    loud = (b"\x00\x40") * 320
    a, b = _call(), _call()
    assert a.mic_activity(loud, 0.01, 1.0) == b.mic_activity(loud, 0.01, 1.0, rms=pcm16_rms(loud))
    a.state = b.state = "saying"
    assert (
        a.mic_activity(loud, 0.01, 5.0) is None and b.mic_activity(loud, 0.01, 5.0, rms=0.5) is None
    )
