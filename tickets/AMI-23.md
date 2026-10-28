Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md

# AMI-23: WebRTC audio transport (owner decision; replaces WebSocket audio) (8 pts, blocked by: AMI-22)

## Summary

The owner decided on 2026-10-22 that browser audio must travel over WebRTC, not WebSocket binary frames. This deviates from the architecture document ("Replaced: WebSocket audio"), and the deviation is recorded in DECISIONS.md. The WebSocket stays for signaling and the JSON event protocol; only the two audio directions move to an `RTCPeerConnection`. The backend terminates the peer connection with **aiortc**, converts the inbound Opus track to 16 kHz mono PCM for Live and the answer buffer, and plays Live's 24 kHz PCM out as an outbound audio track. Because aiortc pulls the outbound track in real time, the backend now knows when playback ends and emits `playback_done` itself; the browser no longer sends it and no longer needs a playback queue or an `interrupted` flush (the server simply drops its outbound queue).

Deliver it in the dev room first (AMI-22's page), so the owner can test; the SvelteKit room (AMI-12/AMI-13) then reuses the same `src/lib/rtc.ts` instead of the worklet/playback queue.

## Protocol changes (update the Shared Contracts table in IMPLEMENTATION_PLAN.md)

| Direction | Message | Purpose |
|---|---|---|
| Client → server | `{event:"auth", ...}` | unchanged, first frame |
| Client → server | `{event:"offer", sdp}` | SDP offer with one `sendrecv` audio transceiver (Opus, 48 kHz) |
| Client → server | `{event:"ice", candidate}` | trickle ICE (optional; aiortc works with non-trickle too) |
| Server → client | `{event:"answer", sdp}` | SDP answer |
| Server → client | `{event:"ice", candidate}` | trickle ICE |
| Client → server | `{event:"end"}` | unchanged |
| Server → client | `interrupted`, `progress`, `inactivity_warning`, `ended`, dev-only `report` | unchanged |
| removed | binary frames both ways, `playback_done` from client | audio is on the peer connection; `playback_done` is produced server-side |

## Implementation Steps

1. **Dependencies** — `backend/pyproject.toml`: add `aiortc>=1.9`, `av>=12` to `dependencies`. (`av` ships binary wheels; no system ffmpeg needed.)

2. **Transport module** — `backend/app/rtc.py`
   ```python
   from __future__ import annotations
   import asyncio, fractions, time
   from aiortc import RTCPeerConnection, RTCSessionDescription, MediaStreamTrack
   from aiortc.mediastreams import AudioStreamTrack
   from av import AudioFrame, AudioResampler
   import numpy as np
   from app.call import Call, PlaybackDone
   from app.log import get_logger

   log = get_logger("rtc")
   OUT_RATE, FRAME_MS = 24000, 20
   OUT_SAMPLES = OUT_RATE * FRAME_MS // 1000          # 480 samples per 20 ms frame

   class LiveOutTrack(AudioStreamTrack):
       """Pulls 24 kHz PCM from call.to_client (bytes items only) and emits 20 ms frames in real time.
       When the queue drains after audio was playing, puts PlaybackDone on call.inbox."""
       kind = "audio"
       def __init__(self, call: Call) -> None:
           super().__init__()
           self.call, self.buf, self.pts, self.playing = call, bytearray(), 0, False
           self._t0: float | None = None
       def flush(self) -> None:                        # on `interrupted`
           self.buf.clear(); self.playing = False
       async def recv(self) -> AudioFrame:
           # pace to real time
           if self._t0 is None: self._t0 = time.monotonic()
           due = self._t0 + self.pts / OUT_RATE
           await asyncio.sleep(max(0.0, due - time.monotonic()))
           need = OUT_SAMPLES * 2
           while len(self.buf) < need and not self.call.audio_out.empty():
               self.buf.extend(self.call.audio_out.get_nowait())
           if len(self.buf) >= need:
               chunk, self.buf = bytes(self.buf[:need]), self.buf[need:]
               self.playing = True
           else:
               chunk = bytes(need)                      # silence
               if self.playing and not self.buf:
                   self.playing = False
                   await self.call.inbox.put(PlaybackDone())
                   log.info("playback_done (server-side)")
           frame = AudioFrame(format="s16", layout="mono", samples=OUT_SAMPLES)
           frame.planes[0].update(chunk)
           frame.sample_rate, frame.pts, frame.time_base = OUT_RATE, self.pts, fractions.Fraction(1, OUT_RATE)
           self.pts += OUT_SAMPLES
           return frame

   async def pump_mic(track: MediaStreamTrack, call: Call) -> None:
       """Inbound Opus track → 16 kHz mono s16 → call.to_live (same bytes the WebSocket path sent)."""
       rs = AudioResampler(format="s16", layout="mono", rate=16000)
       while True:
           frame = await track.recv()
           for f in rs.resample(frame):
               await call.to_live.put(f.planes[0].to_bytes())

   async def open_peer(call: Call, offer_sdp: str) -> tuple[RTCPeerConnection, LiveOutTrack, str]:
       pc = RTCPeerConnection()
       out = LiveOutTrack(call)
       pc.addTrack(out)
       @pc.on("track")
       def on_track(track):  # noqa: ANN001
           if track.kind == "audio":
               asyncio.ensure_future(pump_mic(track, call))
       await pc.setRemoteDescription(RTCSessionDescription(sdp=offer_sdp, type="offer"))
       await pc.setLocalDescription(await pc.createAnswer())
       return pc, out, pc.localDescription.sdp
   ```
   - `Call` gets a separate `audio_out: asyncio.Queue[bytes]` for PCM so `to_client` carries only JSON events; the bridge's gate puts audio on `audio_out` (one-line change in `live/session.py`, keep a `to_client` fallback flag for the mic client, which has no browser).
   - Timing note: `playback_done` fires when the last outbound frame leaves the server; add ~100–200 ms for network and jitter buffer. The inactivity clock tolerates that.

3. **Session wiring** — `backend/app/routes/_session.py`: in `run_session`, handle `offer` → `open_peer` → send `answer`; `ice` → `pc.addIceCandidate`; on `interrupted` from the bridge also call `out.flush()`; on end, `await pc.close()`. The client-reader no longer accepts binary frames or `playback_done` (log and ignore if received). The client-writer sends only JSON.

4. **Dev page** — `backend/app/static/dev.html`: replace the worklet, `playChunk`, `flush` and `playback_done` with:
   ```js
   const pc = new RTCPeerConnection({ iceServers: [] });        // same host; no STUN needed
   const mic = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } });
   mic.getTracks().forEach((t) => pc.addTrack(t, mic));
   pc.ontrack = (e) => { const a = new Audio(); a.srcObject = e.streams[0]; a.play(); };
   pc.onicecandidate = (e) => { if (e.candidate && ws.readyState === 1) ws.send(JSON.stringify({ event: 'ice', candidate: e.candidate })); };
   const offer = await pc.createOffer({ offerToReceiveAudio: true });
   await pc.setLocalDescription(offer);
   ws.send(JSON.stringify({ event: 'offer', sdp: offer.sdp }));
   // onEvent: 'answer' → pc.setRemoteDescription({type:'answer', sdp}); 'ice' → pc.addIceCandidate(candidate)
   ```
   Keep the log panel, counter, banner, End. Remove the `interrupted` flush (no local queue to flush).

5. **Mic client** — `scripts/mic_client.py` keeps the direct PCM path (no browser); unchanged.

6. **SvelteKit** — amend AMI-12/AMI-13: `src/lib/rtc.ts` (the code in step 4 as a typed module) replaces `mic-worklet.ts`/`playback.ts`; `ws.ts` drops binary handling and `playback_done`; adds `offer/answer/ice`. Update those tickets' Files/Tests sections when AMI-23 lands.

7. **Docs** — DECISIONS.md: "Audio transport is WebRTC (owner decision 2026-10-22), deviating from the document's WebSocket audio; signaling and events stay on the WebSocket; `playback_done` is server-derived." README: dev room section (no change for the user beyond the browser's WebRTC permission prompt), note that aiortc listens on ephemeral UDP ports on the host, so a firewall between browser and backend must allow UDP (localhost is fine).

## Files to Modify

| File | Action | Description |
|---|---|---|
| `backend/pyproject.toml` | Modify | aiortc, av |
| `backend/app/rtc.py` | Create | `LiveOutTrack`, `pump_mic`, `open_peer` |
| `backend/app/call.py` | Modify | `audio_out` queue |
| `backend/app/live/session.py` | Modify | gate forwards audio to `audio_out` |
| `backend/app/routes/_session.py` | Modify | offer/answer/ice, pc lifecycle, drop binary + client playback_done |
| `backend/app/static/dev.html` | Modify | RTCPeerConnection instead of worklet/queue |
| `backend/tests/test_rtc.py` | Create | track pacing, playback_done emission, resampler |
| `backend/tests/test_dev_room.py` | Modify | signaling round-trip over the fake bridge |
| `tickets/AMI-12.md`, `tickets/AMI-13.md` | Modify | point at `rtc.ts` |

## Tests

### File: `backend/tests/test_rtc.py`

```python
import asyncio
import numpy as np
import pytest
from av import AudioFrame

from app.call import Call, InactivityClock, PlaybackDone
from app.rtc import OUT_SAMPLES, LiveOutTrack, pump_mic


@pytest.fixture
def call() -> Call:
    return Call("i1", "u1", InactivityClock(60, 120))


async def test_out_track_emits_silence_then_audio_then_playback_done(call: Call) -> None:
    track = LiveOutTrack(call)
    f = await track.recv()
    assert f.samples == OUT_SAMPLES and bytes(f.planes[0]) == bytes(OUT_SAMPLES * 2)
    await call.audio_out.put(b"\x01\x00" * OUT_SAMPLES * 2)      # two frames of audio
    f1, f2 = await track.recv(), await track.recv()
    assert bytes(f1.planes[0])[:2] == b"\x01\x00" and bytes(f2.planes[0])[:2] == b"\x01\x00"
    await track.recv()                                            # drained → silence + PlaybackDone
    assert isinstance(call.inbox.get_nowait(), PlaybackDone)


async def test_out_track_paces_to_real_time(call: Call) -> None:
    track = LiveOutTrack(call)
    t0 = asyncio.get_event_loop().time()
    for _ in range(10):
        await track.recv()
    assert asyncio.get_event_loop().time() - t0 >= 0.18           # 10 × 20 ms minus slack


async def test_flush_drops_queued_audio(call: Call) -> None:
    track = LiveOutTrack(call)
    await call.audio_out.put(b"\x01\x00" * OUT_SAMPLES)
    await track.recv()                                            # starts playing
    track.flush()
    f = await track.recv()
    assert bytes(f.planes[0]) == bytes(OUT_SAMPLES * 2)


class _FakeTrack:
    def __init__(self, frames: list[AudioFrame]) -> None:
        self.frames = frames
    async def recv(self) -> AudioFrame:
        if not self.frames:
            raise asyncio.CancelledError
        return self.frames.pop(0)


async def test_pump_mic_resamples_48k_stereo_to_16k_mono(call: Call) -> None:
    pcm = (np.sin(np.linspace(0, 100, 960)) * 10000).astype(np.int16)
    frame = AudioFrame.from_ndarray(np.stack([pcm, pcm]).reshape(1, -1), format="s16", layout="stereo")
    frame.sample_rate = 48000
    with pytest.raises(asyncio.CancelledError):
        await pump_mic(_FakeTrack([frame]), call)
    out = b"".join(call.to_live.get_nowait() for _ in range(call.to_live.qsize()))
    assert 300 * 2 <= len(out) <= 340 * 2                          # 960/3 = 320 samples ± resampler delay
```

### File: `backend/tests/test_dev_room.py` (add)

```python
def test_dev_socket_answers_sdp_offer(client, monkeypatch):
    from aiortc import RTCPeerConnection
    import asyncio
    pc = RTCPeerConnection()
    pc.addTransceiver("audio", direction="sendrecv")
    offer = asyncio.get_event_loop().run_until_complete(pc.createOffer())
    with client.websocket_connect("/ws/dev") as ws:
        ws.send_text(json.dumps({"event": "offer", "sdp": offer.sdp}))
        while True:
            m = json.loads(ws.receive_text())
            if m["event"] == "answer":
                assert "m=audio" in m["sdp"]
                break
        ws.send_text(json.dumps({"event": "end"}))
```

## Acceptance Criteria

- [ ] Dev room: browser sends an SDP offer, gets an answer, the interviewer is heard through the remote track, the mic reaches Live, interruption stops playback within ~200 ms, and the inactivity nudge fires 60 s after the server-derived `playback_done`
- [ ] No binary WebSocket frames in either direction; `playback_done` from the client is ignored with a log line
- [ ] `[rtc]` log lines: peer connected/closed, playback_done, flush
- [ ] DECISIONS.md and IMPLEMENTATION_PLAN.md protocol table updated; AMI-12/AMI-13 amended
- [ ] All tests passing (`make test`)
- [ ] No type errors (`cd backend && mypy app` or `ruff check`)
