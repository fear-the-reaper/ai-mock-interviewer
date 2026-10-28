"""WebRTC transport (AMI-23): out-track pacing, server-side playback_done, inbound resampling."""

from __future__ import annotations

import asyncio

import numpy as np
import pytest
from av import AudioFrame

from app.call import Call, InactivityClock, PlaybackDone
from app.rtc import OUT_FRAME_BYTES, OUT_SAMPLES, LiveOutTrack, pump_mic


class Clock:
    """Virtual time for the track: `sleep` advances `now` without waiting."""

    def __init__(self) -> None:
        self.t = 0.0
        self.slept: list[float] = []

    def now(self) -> float:
        return self.t

    async def sleep(self, s: float) -> None:
        self.slept.append(s)
        self.t += s
        await asyncio.sleep(0)


@pytest.fixture
def call() -> Call:
    c = Call("i1", "u1", InactivityClock(60, 120))
    c.audio_transport = "rtc"
    return c


async def _settle() -> None:
    for _ in range(10):
        await asyncio.sleep(0)


async def test_silence_then_audio_then_marker_gives_playback_done(call: Call) -> None:
    clk = Clock()
    track = LiveOutTrack(call, sleep=clk.sleep, now=clk.now)
    f = await track.recv()
    assert f.samples == OUT_SAMPLES and bytes(f.planes[0]) == bytes(OUT_FRAME_BYTES)
    await call.put_audio(b"\x01\x00" * OUT_SAMPLES * 2)  # two frames of audio
    await call.end_audio_turn()  # the bridge's end-of-turn marker
    f1, f2 = await track.recv(), await track.recv()
    assert bytes(f1.planes[0])[:2] == b"\x01\x00" and bytes(f2.planes[0])[:2] == b"\x01\x00"
    assert track.playing and call.inbox.empty()
    await track.recv()  # drained: silence, marker reached → PlaybackDone after the tail
    await _settle()
    assert isinstance(call.inbox.get_nowait(), PlaybackDone)
    assert track.turns_played == 1 and not track.playing


async def test_recv_paces_to_real_time(call: Call) -> None:
    clk = Clock()
    track = LiveOutTrack(call, sleep=clk.sleep, now=clk.now)
    for _ in range(10):
        await track.recv()
    # ten 20 ms frames: the track slept up to 0.2 s of virtual time
    assert 0.18 <= sum(clk.slept) <= 0.2
    assert track.frames_sent == 10


async def test_flush_drops_unplayed_audio_and_cancels_playback_done(call: Call) -> None:
    clk = Clock()
    track = LiveOutTrack(call, sleep=clk.sleep, now=clk.now)
    await call.put_audio(b"\x01\x00" * OUT_SAMPLES * 3)
    await call.end_audio_turn()
    await track.recv()  # starts playing
    assert track.playing
    call.flush_audio()  # what the bridge does on `interrupted`
    assert call.audio_out.empty() and not track.playing
    f = await track.recv()
    assert bytes(f.planes[0]) == bytes(OUT_FRAME_BYTES)
    await _settle()
    assert call.inbox.empty()  # no playback_done for a flushed turn


async def test_ws_transport_still_uses_to_client() -> None:
    c = Call("i1", "u1", InactivityClock(60, 120))  # default transport "ws" (mic client)
    await c.put_audio(b"\x01\x02")
    await c.end_audio_turn()
    c.flush_audio()
    assert c.to_client.get_nowait() == b"\x01\x02" and c.audio_out.empty()


class _FakeTrack:
    def __init__(self, frames: list[AudioFrame]) -> None:
        self.frames = frames

    async def recv(self) -> AudioFrame:
        if not self.frames:
            from aiortc.mediastreams import MediaStreamError

            raise MediaStreamError
        return self.frames.pop(0)


async def test_pump_mic_resamples_48k_stereo_to_16k_mono(call: Call) -> None:
    pcm = (np.sin(np.linspace(0, 100, 960)) * 10000).astype(np.int16)
    interleaved = np.empty(1920, dtype=np.int16)
    interleaved[0::2] = pcm
    interleaved[1::2] = pcm
    frame = AudioFrame.from_ndarray(interleaved.reshape(1, -1), format="s16", layout="stereo")
    frame.sample_rate = 48000
    frame.pts = 0
    await pump_mic(_FakeTrack([frame]), call)  # returns when the fake track ends
    out = b"".join(call.to_live.get_nowait() for _ in range(call.to_live.qsize()))
    assert 280 * 2 <= len(out) <= 340 * 2  # 960/3 = 320 samples ± resampler delay
    assert call.mic_bytes == len(out)


async def test_peer_switches_transport_on_offer_before_answer() -> None:
    """Audio approved during ICE negotiation must queue on the track, not leak over the socket."""
    from app.rtc import RtcPeer

    c = Call("i1", "u1", InactivityClock(60, 120))
    assert c.audio_transport == "ws"
    peer = RtcPeer(c)
    assert c.audio_transport == "rtc" and c.audio_flush is not None
    await c.put_audio(b"\x01\x00" * 10)
    assert c.to_client.empty() and not c.audio_out.empty()
    await peer.close()
