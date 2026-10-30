"""WebRTC audio transport (AMI-23, owner decision; deviates from the document's WebSocket audio).

The WebSocket keeps signaling (`offer` / `answer` / `ice`) and the JSON events; only the two
audio directions move to an RTCPeerConnection terminated here with aiortc:

- inbound: the browser's Opus track → 16 kHz mono s16 PCM → `call.to_live` (the same bytes the
  WebSocket path fed to the Live bridge, so the answer buffer and Live see no difference);
- outbound: `call.audio_out` (24 kHz PCM from the gate) → 20 ms frames pulled by aiortc in real
  time. Because the server paces playback, it knows when the candidate has heard the line: the
  bridge puts a marker (the Live turn index) after each spoken turn and the track reports
  `PlaybackDone(turn)` when that marker is reached (+ RTC_PLAYBACK_TAIL_S for network and jitter
  buffer). The loop decides whether that turn was the line or only an acknowledgement (AMI-29).
  The browser no longer sends `playback_done` and needs no playback queue or `interrupted` flush.
"""

from __future__ import annotations

import asyncio
import fractions
import time
from typing import Any

from aiortc import RTCConfiguration, RTCIceServer, RTCPeerConnection, RTCSessionDescription
from aiortc.mediastreams import AudioStreamTrack, MediaStreamError, MediaStreamTrack
from aiortc.sdp import candidate_from_sdp
from av import AudioFrame, AudioResampler

from app.call import Call, PlaybackDone
from app.config import get_settings
from app.log import get_logger
from app.netconfig import ice_hosts, ice_servers

log = get_logger("rtc")
OUT_RATE = 24000
FRAME_MS = 20
OUT_SAMPLES = OUT_RATE * FRAME_MS // 1000  # 480 samples per 20 ms frame
OUT_FRAME_BYTES = OUT_SAMPLES * 2
IN_RATE = 16000
RTC_PLAYBACK_TAIL_S = 0.15  # network + jitter buffer after the last frame leaves the server


class LiveOutTrack(AudioStreamTrack):
    """Outbound track: pulls 24 kHz PCM from `call.audio_out`, emits 20 ms frames in real time.

    An int (the Live turn index) or None item in the queue marks the end of a spoken turn: when
    it is reached (all audio before it has been handed to aiortc) the track sleeps
    RTC_PLAYBACK_TAIL_S and puts PlaybackDone(turn) on `call.inbox`. `flush()` (candidate
    interrupted) drops buffered audio and pending markers.
    """

    kind = "audio"

    def __init__(
        self, call: Call, *, sleep: Any = asyncio.sleep, now: Any = time.monotonic
    ) -> None:
        super().__init__()
        self.call = call
        self.buf = bytearray()
        self.pts = 0
        self.playing = False
        self.frames_sent = 0
        self.audio_frames_sent = 0
        self.turns_played = 0
        self._pending_markers: list[int | None] = []  # turn index per marker, in order
        self._sleep = sleep
        self._now = now
        self._t0: float | None = None
        self._generation = 0  # bumped by flush() so a pending marker task is dropped
        call.audio_flush = self.flush

    def flush(self) -> None:
        dropped = len(self.buf) / (OUT_RATE * 2)
        self.buf.clear()
        self.playing = False
        self._pending_markers.clear()
        self._generation += 1
        log.info("flush: dropped %.1fs of unplayed interviewer audio", dropped)

    def _pull(self) -> None:
        """Move queued chunks into the frame buffer until a frame is available or a marker hits."""
        while len(self.buf) < OUT_FRAME_BYTES and not self.call.audio_out.empty():
            item = self.call.audio_out.get_nowait()
            if item is None or isinstance(item, int):
                self._pending_markers.append(item)
                continue
            self.buf.extend(item)

    async def _playback_done(self, generation: int, turn: int | None) -> None:
        await self._sleep(RTC_PLAYBACK_TAIL_S)
        if generation != self._generation:
            return  # flushed meanwhile: the candidate interrupted, no playback_done
        self.turns_played += 1
        log.info(
            "playback_done turn=%s (server-side, turn audio fully sent + %.0fms)",
            "-" if turn is None else turn,
            RTC_PLAYBACK_TAIL_S * 1000,
        )
        await self.call.inbox.put(PlaybackDone(turn=turn))

    async def recv(self) -> AudioFrame:
        if self._t0 is None:
            self._t0 = self._now()
        due = self._t0 + self.pts / OUT_RATE
        delay = due - self._now()
        if delay > 0:
            await self._sleep(delay)
        self._pull()
        if len(self.buf) >= OUT_FRAME_BYTES:
            chunk = bytes(self.buf[:OUT_FRAME_BYTES])
            del self.buf[:OUT_FRAME_BYTES]
            self.playing = True
            self.audio_frames_sent += 1
        else:
            chunk = bytes(OUT_FRAME_BYTES)  # silence keeps the track's clock running
            if self.playing and not self.buf:
                self.playing = False
            while self._pending_markers:
                turn = self._pending_markers.pop(0)
                asyncio.ensure_future(self._playback_done(self._generation, turn))
        frame = AudioFrame(format="s16", layout="mono", samples=OUT_SAMPLES)
        frame.planes[0].update(chunk)
        frame.sample_rate = OUT_RATE
        frame.pts = self.pts
        frame.time_base = fractions.Fraction(1, OUT_RATE)
        self.pts += OUT_SAMPLES
        self.frames_sent += 1
        return frame


async def pump_mic(track: MediaStreamTrack, call: Call, *, ws_log: Any = None) -> None:
    """Inbound track → 16 kHz mono s16 → `call.to_live`, with the same per-second accounting
    the WebSocket reader does (`got the audio from FE`)."""
    rs = AudioResampler(format="s16", layout="mono", rate=IN_RATE)
    frames = 0
    try:
        while True:
            frame = await track.recv()
            if not isinstance(frame, AudioFrame):
                continue
            frames += 1
            for f in rs.resample(frame):
                data = bytes(f.planes[0])[: f.samples * 2]
                if not data:
                    continue
                log.debug(
                    "interview=%s mic frame %d bytes state=%s",
                    call.interview_id,
                    len(data),
                    call.state,
                )
                if line := call.mic_received(len(data)):
                    (ws_log or log).info("interview=%s %s", call.interview_id, line)
                await call.to_live.put(data)
    except MediaStreamError:
        log.info("interview=%s inbound track ended after %d frames", call.interview_id, frames)


def rtc_configuration() -> RTCConfiguration:
    """AMI-53: aiortc gathers its candidates with ICE_SERVERS. Always an explicit list: aiortc's
    own default (no configuration) is Google STUN, so local runs now gather host candidates only,
    as the browser always did, and production gets STUN from netconfig's default."""
    return RTCConfiguration(
        iceServers=[
            RTCIceServer(urls=s.urls, username=s.username, credential=s.credential)
            for s in ice_servers(get_settings())
        ]
    )


def candidate_types(sdp: str) -> dict[str, int]:
    """Count the `a=candidate` lines of an SDP by type (host, srflx, prflx, relay)."""
    counts: dict[str, int] = {}
    for line in sdp.splitlines():
        if not line.startswith("a=candidate:"):
            continue
        parts = line.split()
        if "typ" in parts[:-1]:
            typ = parts[parts.index("typ") + 1]
            counts[typ] = counts.get(typ, 0) + 1
    return counts


def _fmt_types(counts: dict[str, int]) -> str:
    return " ".join(f"{t}={n}" for t, n in sorted(counts.items())) or "none"


class RtcPeer:
    """One peer connection per interview: made on the client's `offer`, closed with the session."""

    def __init__(self, call: Call) -> None:
        self.call = call
        self.pc = RTCPeerConnection(configuration=rtc_configuration())
        self.out = LiveOutTrack(call)
        self._mic_task: asyncio.Task[None] | None = None
        self.pc.addTrack(self.out)
        # Switch the transport as soon as the client has offered: audio approved while ICE is
        # still negotiating queues on the track instead of leaking out as WebSocket frames.
        call.audio_transport = "rtc"

        @self.pc.on("track")
        def on_track(track: MediaStreamTrack) -> None:
            if track.kind == "audio":
                log.info("interview=%s inbound audio track %s", call.interview_id, track.id)
                self._mic_task = asyncio.ensure_future(
                    pump_mic(track, call, ws_log=get_logger("ws"))
                )

        @self.pc.on("connectionstatechange")
        async def on_state() -> None:
            log.info("interview=%s peer connection %s", call.interview_id, self.pc.connectionState)

    async def answer(self, offer_sdp: str) -> str:
        await self.pc.setRemoteDescription(RTCSessionDescription(sdp=offer_sdp, type="offer"))
        await self.pc.setLocalDescription(await self.pc.createAnswer())  # gathers every candidate
        iid = self.call.interview_id
        log.info("interview=%s answered offer; audio transport=rtc", iid)
        sdp = self.pc.localDescription.sdp
        local = candidate_types(sdp)
        hosts = ice_hosts(ice_servers(get_settings()))
        log.info(
            "interview=%s local ICE candidates %s (ice servers: %s); offer carried %s",
            iid,
            _fmt_types(local),
            ", ".join(hosts) or "none",
            _fmt_types(candidate_types(offer_sdp)),
        )
        if hosts and not (local.get("srflx") or local.get("relay")):
            # Behind GCP's 1:1 NAT the host candidate is the private IP: without the STUN
            # answer, browsers on other networks have no address to reach.
            log.warning(
                "interview=%s no server-reflexive or relay candidate: STUN/TURN unreachable? "
                "Browsers outside this network cannot connect over WebRTC",
                iid,
            )
        return sdp

    async def add_ice(self, candidate: dict[str, Any]) -> None:
        cand = candidate.get("candidate") or ""
        if not cand:
            return  # end-of-candidates
        if cand.startswith("candidate:"):
            cand = cand.split(":", 1)[1]
        ice = candidate_from_sdp(cand)
        ice.sdpMid = candidate.get("sdpMid")
        ice.sdpMLineIndex = candidate.get("sdpMLineIndex")
        # The type only: candidate addresses are the candidate's network details.
        log.info(
            "interview=%s remote ICE candidate typ=%s protocol=%s",
            self.call.interview_id,
            ice.type,
            ice.protocol,
        )
        await self.pc.addIceCandidate(ice)

    async def close(self) -> None:
        if self._mic_task is not None:
            self._mic_task.cancel()
        await self.pc.close()
        log.info(
            "interview=%s peer closed: %d frames sent (%d with audio), %d turns played",
            self.call.interview_id,
            self.out.frames_sent,
            self.out.audio_frames_sent,
            self.out.turns_played,
        )
