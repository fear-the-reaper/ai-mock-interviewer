"""The Call object shared by the Live bridge and the Brain loop for one interview.

Queues, the per-answer audio buffer, the inactivity clock and the inbox event types.
"""

from __future__ import annotations

import asyncio
import math
import time
from array import array
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from app.log import get_logger

SpeakState = Literal["listening", "thinking", "saying"]
AudioTransport = Literal["ws", "rtc"]
MIC_BYTES_PER_S = 32000  # 16 kHz mono 16-bit
_live_log = get_logger("live")


@dataclass
class ToolCall:
    """Live called next_line. `nudge` is True when it followed the '[silent 60s]' text turn."""

    id: str
    nudge: bool = False
    state: SpeakState = "listening"  # interviewer state when Live called (the loop branches on it)


@dataclass
class InputTranscript:
    """A non-empty chunk of Live's input transcription. `at` is the bridge clock time it arrived."""

    text: str
    at: float


@dataclass
class MicActivity:
    """Raw mic energy above the threshold while the candidate may be speaking (document,
    "Inactivity": reset the clock on mic energy, because Live transcribes only at the end of an
    utterance). Rate-limited by the bridge to one per second."""

    at: float
    rms: float


@dataclass
class SpeechStarted:
    """Live's first approved audio for the latest tool response was forwarded (THINKING→SAYING
    for that response). The loop commits the pending Brain decision on this (AMI-27)."""

    turn: int = 0


@dataclass
class TurnComplete:
    """Live's turn ended (normally or interrupted). Carries that turn's output transcript.
    `spoke` is True when the turn forwarded audio (the browser may still be playing it).

    `delivered` (AMI-29) is True when this turn carried the Brain's latest non-empty line, False
    when its audio was only an acknowledgement ("Thank you.") spoken while a line was pending or
    being decided. Only a delivered turn may end SAYING, start the inactivity clock or commit a
    decision. None means the sender does not distinguish (mic client, stubs): treated as `spoke`.
    """

    output_transcript: str = ""
    spoke: bool = False
    turn: int = 0
    spoke_s: float = 0.0  # seconds of audio forwarded in this turn
    delivered: bool | None = None
    interrupted: bool = False  # the candidate cut the turn off (Live reported `interrupted`)
    # BUGS.md #8: the line had been sent and this turn, which began after it, did not carry it
    # (`<no speech>`, a bare acknowledgement, or a silent turn). The loop re-prompts Live.
    missed_line: bool = False


@dataclass
class PlaybackDone:
    """The candidate has heard a turn's audio. `turn` is the Live turn it belongs to when the
    server derived it (WebRTC end-of-turn marker); None when a client reported it (WebSocket
    audio, mic client), which cannot tell an acknowledgement from the line (AMI-29)."""

    turn: int | None = None


@dataclass
class ClientEnd:
    pass


@dataclass
class FeedbackReady:
    """AMI-30: the spoken feedback is prepared (grading + final analysis done)."""


@dataclass
class SocketClosed:
    pass


@dataclass
class LiveError:
    exc: BaseException


Event = (
    ToolCall
    | InputTranscript
    | MicActivity
    | SpeechStarted
    | TurnComplete
    | PlaybackDone
    | FeedbackReady
    | ClientEnd
    | SocketClosed
    | LiveError
)


def pcm16_rms(chunk: bytes) -> float:
    """RMS of 16-bit little-endian mono PCM, normalised to 0..1 (0 for an empty chunk)."""
    n = len(chunk) // 2
    if n == 0:
        return 0.0
    samples = array("h")
    samples.frombytes(chunk[: n * 2])
    return math.sqrt(sum(s * s for s in samples) / n) / 32768.0


class InactivityClock:
    """Owned by the Brain loop (AMI-14); the bridge and the route only feed it through events.

    Rules (overview, "Inactivity"): start on playback_done; pause while Live speaks or next_line
    runs; reset on any non-empty input transcription; warn at warn_s; cancel at cancel_s *total*.
    `now` is injectable so tests control time.
    """

    def __init__(
        self, warn_s: float, cancel_s: float, now: Callable[[], float] = time.monotonic
    ) -> None:
        if not 0 < warn_s < cancel_s:
            raise ValueError("need 0 < warn_s < cancel_s")
        self.warn_s = warn_s
        self.cancel_s = cancel_s
        self._now = now
        self._segment_start: float | None = None  # None while stopped or paused
        self._accumulated = 0.0
        self._started = False
        self.nudged = False

    @property
    def started(self) -> bool:
        return self._started

    @property
    def running(self) -> bool:
        return self._segment_start is not None

    def now(self) -> float:
        return self._now()

    def start(self) -> None:
        """playback_done: start the clock, or resume it if it was paused."""
        if not self._started:
            self._started = True
            self._accumulated = 0.0
            self.nudged = False
        if self._segment_start is None:
            self._segment_start = self._now()

    def pause(self) -> None:
        """Live is speaking or next_line is running."""
        if self._segment_start is not None:
            self._accumulated += self._now() - self._segment_start
            self._segment_start = None

    def reset(self) -> None:
        """Non-empty input transcription: back to zero, keep running/paused state as is."""
        self._accumulated = 0.0
        self.nudged = False
        if self._segment_start is not None:
            self._segment_start = self._now()

    def stop(self) -> None:
        self._started = False
        self._segment_start = None
        self._accumulated = 0.0
        self.nudged = False

    def elapsed(self) -> float:
        if not self._started:
            return 0.0
        live = (self._now() - self._segment_start) if self._segment_start is not None else 0.0
        return self._accumulated + live

    def seconds_to_cancel(self) -> float:
        return max(0.0, self.cancel_s - self.elapsed())

    def time_left(self) -> float | None:
        """Seconds until the next deadline (warn, then cancel); None while not running."""
        if not self.running:
            return None
        target = self.cancel_s if self.nudged else self.warn_s
        return max(0.0, target - self.elapsed())


class EndOfAnswer(bytes):
    """AMI-40: a zero-length marker on `to_live`: the candidate pressed "Done answering". It
    travels behind the mic audio already queued, so Live gets every frame before the end."""


END_OF_ANSWER = EndOfAnswer()


@dataclass
class ConnInfo:
    """AMI-56: the browser's connection for this interview, for the [ws]/[rtc] lines and the
    summary's `client` block. Times are ms: the WebSocket ones from the connect attempt, the
    WebRTC ones from the offer."""

    user_agent: str = ""
    origin: str = ""
    ip: str = ""
    t0: float = field(default_factory=time.monotonic)  # the WebSocket connect attempt
    accept_ms: int | None = None
    auth_ms: int | None = None
    pings: int = 0
    offer_at: float | None = None
    offer_ms: int | None = None
    answer_ms: int | None = None
    ice_connected_ms: int | None = None
    connected_ms: int | None = None
    first_audio_in_ms: int | None = None
    first_audio_out_ms: int | None = None
    selected_pair: str | None = None
    local_candidates: dict[str, int] = field(default_factory=dict)
    remote_candidates: dict[str, int] = field(default_factory=dict)

    def since_connect(self) -> int:
        return int((time.monotonic() - self.t0) * 1000)

    def since_offer(self) -> int | None:
        return None if self.offer_at is None else int((time.monotonic() - self.offer_at) * 1000)

    def summary(self, log_file: str | None = None, log_file_present: bool = False) -> dict:
        return {
            "user_agent": self.user_agent,
            "origin": self.origin,
            "log_file": log_file,
            "log_file_present": log_file_present,
            "ws": {"accept_ms": self.accept_ms, "auth_ms": self.auth_ms, "pings": self.pings},
            "rtc": {
                "offer_ms": self.offer_ms,
                "answer_ms": self.answer_ms,
                "ice_connected_ms": self.ice_connected_ms,
                "connected_ms": self.connected_ms,
                "first_audio_in_ms": self.first_audio_in_ms,
                "first_audio_out_ms": self.first_audio_out_ms,
                "selected_pair": self.selected_pair,
                "local_candidates": dict(self.local_candidates),
                "remote_candidates": dict(self.remote_candidates),
            },
        }


@dataclass
class Call:
    """Shared between the Live bridge and the Brain loop for one interview."""

    interview_id: str
    user_id: str
    clock: InactivityClock
    to_live: asyncio.Queue[bytes] = field(default_factory=asyncio.Queue)
    to_client: asyncio.Queue[bytes | dict] = field(default_factory=asyncio.Queue)
    inbox: asyncio.Queue[Event] = field(default_factory=asyncio.Queue)
    # Interviewer audio (24 kHz PCM) leaves through one of two transports (AMI-23):
    #   "ws":  bytes items on `to_client` (mic client, and any WebSocket-audio client);
    #   "rtc": `audio_out`, drained in real time by app.rtc.LiveOutTrack; an int item (the
    #          Live turn index; None when unknown) marks the end of a spoken turn so the track
    #          can report server-side PlaybackDone(turn) once it has been played.
    audio_transport: AudioTransport = "ws"
    # AMI-38: the interviewer persona (style only) for Live's voice prompt; "" = the default.
    persona: str = ""
    audio_out: asyncio.Queue[bytes | int | None] = field(default_factory=asyncio.Queue)
    audio_flush: Callable[[], None] | None = None  # set by the rtc track: drop buffered audio
    answer_buffer: bytearray = field(default_factory=bytearray)
    # Interviewer speaking state, owned by the bridge/loop, mirrored to the client as
    # {event:"state"}. listening: waiting for the candidate; thinking: next_line in flight;
    # saying: approved audio being forwarded / played.
    state: SpeakState = "listening"
    # Mic receive counters (bytes of 16 kHz PCM): total, since the last 1 s log line, and
    # continuously while the interviewer is SAYING (echo / no-headphones detector).
    mic_bytes: int = 0
    mic_frames: int = 0
    mic_bytes_since_log: int = 0
    mic_frames_since_log: int = 0
    mic_bytes_while_saying: int = 0
    mic_echo_warned: bool = False
    # AMI-59: what the per-frame DEBUG lines used to carry, summarised in the per-second lines:
    # frame sizes and every state seen (mic), chunk count and level (sent to Live).
    mic_frame_min: int = 0
    mic_frame_max: int = 0
    mic_states_since_log: list[str] = field(default_factory=list)
    live_bytes_since_log: int = 0  # bytes sent to Live since the last [live] aggregate line
    live_chunks_since_log: int = 0
    live_energy_since_log: float = 0.0  # sum of rms² × samples, for the second's mean level
    live_rms_max_since_log: float = 0.0
    mic_activity_at: float | None = None  # bridge clock time of the last MicActivity event
    buffer_overflow_warned: bool = False
    conn: ConnInfo = field(default_factory=ConnInfo)  # AMI-56: the browser's connection

    def set_state(self, new: SpeakState, **detail: object) -> None:
        """Log the transition under [live] and queue a `state` event. No-op if unchanged."""
        if new == self.state:
            return
        old, self.state = self.state, new
        extra = "".join(f" {k}={v}" for k, v in detail.items())
        _live_log.info("state %s→%s%s", old.upper(), new.upper(), extra)
        self.mic_bytes_while_saying = 0
        self.mic_echo_warned = False
        self.to_client.put_nowait({"event": "state", "state": new})

    def mic_received(self, n_bytes: int) -> str | None:
        """Account for one mic frame; returns an INFO line once per second of audio, else None.
        AMI-59: the line also gives the frame sizes and every state seen in that second (the
        per-frame DEBUG line it replaces had them for each frame)."""
        self.mic_bytes += n_bytes
        self.mic_frames += 1
        if self.mic_frames_since_log == 0:
            self.mic_frame_min = self.mic_frame_max = n_bytes
        else:
            self.mic_frame_min = min(self.mic_frame_min, n_bytes)
            self.mic_frame_max = max(self.mic_frame_max, n_bytes)
        self.mic_bytes_since_log += n_bytes
        self.mic_frames_since_log += 1
        states = self.mic_states_since_log
        if not states or states[-1] != self.state:
            states.append(self.state)
        if self.state == "saying":
            self.mic_bytes_while_saying += n_bytes
        if self.mic_bytes_since_log < MIC_BYTES_PER_S:
            return None
        sizes = (
            f"{self.mic_frame_min}"
            if self.mic_frame_min == self.mic_frame_max
            else f"{self.mic_frame_min}-{self.mic_frame_max}"
        )
        line = (
            f"got the audio from FE: {self.mic_frames_since_log} frames, "
            f"{self.mic_bytes_since_log} bytes ({sizes} per frame) state={'→'.join(states)}"
        )
        self.mic_bytes_since_log = self.mic_frames_since_log = 0
        self.mic_states_since_log = []
        return line

    def live_sent(self, n_bytes: int, rms: float = 0.0) -> str | None:
        """Account for one chunk forwarded to Live; an INFO line once per second of audio.
        AMI-59: with the chunk count and the level (mean and peak RMS) over that second, which
        the per-chunk DEBUG line it replaces gave chunk by chunk."""
        self.live_bytes_since_log += n_bytes
        self.live_chunks_since_log += 1
        self.live_energy_since_log += rms * rms * (n_bytes // 2)
        self.live_rms_max_since_log = max(self.live_rms_max_since_log, rms)
        if self.live_bytes_since_log < MIC_BYTES_PER_S:
            return None
        samples = self.live_bytes_since_log // 2
        mean = math.sqrt(self.live_energy_since_log / samples) if samples else 0.0
        line = (
            f"process user audio: {self.live_bytes_since_log / MIC_BYTES_PER_S:.1f}s → Live "
            f"({self.live_chunks_since_log} chunks), "
            f"buffer={len(self.answer_buffer) / MIC_BYTES_PER_S:.1f}s state={self.state} "
            f"rms mean={mean:.3f} max={self.live_rms_max_since_log:.3f}"
        )
        self.live_bytes_since_log = self.live_chunks_since_log = 0
        self.live_energy_since_log = self.live_rms_max_since_log = 0.0
        return line

    def mic_activity(
        self, chunk: bytes, threshold: float, now: float, rms: float | None = None
    ) -> float | None:
        """Return the chunk's RMS when it should produce a MicActivity event: energy above
        `threshold`, not while the interviewer is SAYING (that would be echo), and at most once
        per second. None otherwise. `threshold` <= 0 disables the detector. `rms` is the
        chunk's pcm16_rms when the caller has it already (AMI-59: computed once per chunk)."""
        if threshold <= 0 or self.state == "saying":
            return None
        if rms is None:
            rms = pcm16_rms(chunk)
        if rms < threshold:
            return None
        if self.mic_activity_at is not None and now - self.mic_activity_at < 1.0:
            return None
        self.mic_activity_at = now
        return rms

    def mic_echo_suspected(self) -> bool:
        """True once per SAYING turn when mic audio has arrived for > 1 s continuously during it."""
        if (
            self.state == "saying"
            and not self.mic_echo_warned
            and (self.mic_bytes_while_saying > MIC_BYTES_PER_S)
        ):
            self.mic_echo_warned = True
            return True
        return False

    def append_answer(self, chunk: bytes, max_bytes: int) -> bool:
        """Keep the chunk for Check/Flow/grading; trim to the last `max_bytes`.
        Returns True the first time the cap is hit in an overflow episode (caller warns)."""
        self.answer_buffer.extend(chunk)
        if len(self.answer_buffer) <= max_bytes:
            self.buffer_overflow_warned = False
            return False
        del self.answer_buffer[: len(self.answer_buffer) - max_bytes]
        if self.buffer_overflow_warned:
            return False
        self.buffer_overflow_warned = True
        return True

    async def put_audio(self, data: bytes) -> None:
        """Forward approved interviewer audio on the active transport."""
        if self.audio_transport == "rtc":
            await self.audio_out.put(data)
        else:
            await self.to_client.put(data)

    async def end_audio_turn(self, turn: int | None = None) -> None:
        """rtc only: end-of-turn marker; the track emits PlaybackDone(turn) once it is played."""
        if self.audio_transport == "rtc":
            await self.audio_out.put(turn)

    def flush_audio(self) -> None:
        """Candidate interrupted: drop interviewer audio that has not been played yet (rtc)."""
        if self.audio_transport != "rtc":
            return
        while not self.audio_out.empty():
            self.audio_out.get_nowait()
        if self.audio_flush is not None:
            self.audio_flush()

    def peek_answer(self) -> bytes:
        """Everything heard since Live's last turn began (interrupting speech included)."""
        return bytes(self.answer_buffer)

    def clear_answer(self) -> None:
        self.answer_buffer.clear()
