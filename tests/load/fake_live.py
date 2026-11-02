"""AMI-57: a scripted stand-in for Gemini Live, for the load test only (never imported by the app).

`make_connect()` returns a `connect(config)` with the signature `app.live.session.LiveBridge`
expects; `server.py` installs it in place of `default_connect`, and that is the only patch.
Everything the bridge does with the session (the output gate, the transcript gate, the turn
log, the per-interview DEBUG lines) is the production code path.

What the fake does, per the message order in backend/tests/fakes/live.py,
backend/tests/test_live_session.py and the recorded production logs:

- A text turn ("Begin.", "[feedback ready]", "Call next_line now.", "[silent 60s]") is answered
  with a `next_line` tool call, then `turn_complete` (Live sends them together).
- A tool response with a non-empty `say` is spoken in a new turn: an `output_transcription` with
  the first words, then the audio (24 kHz 16-bit PCM from a real voice clip, in CHUNK_MS chunks,
  paced at SPEED x real time) with the rest of the transcript spread across it, then
  `generation_complete` and `turn_complete`. An empty `say` gets no audio (Live stays silent).
- Mic audio goes through an energy VAD with the bridge's VAD_SILENCE_MS. When the candidate has
  spoken and then been silent that long, the fake sends an `input_transcription` (one chunk, as
  Live does at the end of an utterance) with ANSWER_WPS words per second of speech, then a
  `next_line` tool call and `turn_complete`. Speech while the fake speaks interrupts it.
- The client side costs what google-genai 2.33 costs: every send is converted and JSON-encoded
  with the SDK's own converters (base64 for audio), and every received message is decoded and
  validated with the SDK's `_receive` path (JSON, the Vertex converter, pydantic, base64 for
  audio). The websockets library's per-frame DEBUG records are created too (the per-interview
  files drop them, as in production). Not simulated: TLS to Vertex, the websocket framing, Live's
  real burst pacing and the network wait.

The defaults come from the production logs under backend/logs/interviews/ (333 turns): Live
sends 7680-byte (160 ms) chunks at a median 1.07x real time, `Begin.`→tool call ~0.4 s, input
transcript→tool call median 0.23 s, tool response→first audio median 0.5 s, interviewer turns a
median 5.1 s. Each can be overridden with an environment variable (FakeConfig.from_env).
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import itertools
import json
import logging
import math
import os
import random
import wave
from array import array
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any

from google.genai import _common, types
from google.genai import _live_converters as live_converters
from google.genai import _transformers as gt
from google.genai.live import _is_interaction_complete

from app.log import get_logger

log = get_logger("fake")
_WIRE = logging.getLogger("websockets.client")  # google-genai's connection logs frames here

OUT_RATE = 24_000
OUT_BYTES_PER_MS = OUT_RATE * 2 // 1000  # 48
IN_BYTES_PER_MS = 32  # 16 kHz mono 16-bit

# Plausible answer text for the input transcription (the Brain's Check/Flow read it; the fake LM
# ignores it). Long enough to stay above TRANSCRIPT_MIN_WORDS_PER_10S, so the text path is used.
ANSWER_TEXT = (
    "So one of the bigger challenges I faced recently was a migration of our billing service "
    "to a new platform while customers were still using it every day. I started by mapping "
    "every place the old service was called, and then I wrote a short plan with the team so "
    "that everyone knew which part they owned. We moved the read traffic first, behind a flag, "
    "and compared the results for two weeks before we switched any writes. There was one "
    "disagreement about the timeline with another team, and I set up a call where each side "
    "explained its constraints, which helped us agree on a staged cut over. In the end we "
    "finished a week late but without any outage, and I learned to raise risks earlier and to "
    "write them down where the whole team can see them."
).split()


@dataclass
class FakeConfig:
    chunk_ms: int = 160  # Live's audio message size (7680 bytes in the production logs)
    speed: float = 1.07  # audio sent this many times faster than real time
    text_to_tool_s: float = 0.4  # a text turn ("Begin.") → the tool call
    eos_to_tool_s: float = 0.2  # input transcription → the tool call
    response_to_audio_s: float = 0.5  # tool response → the first transcript and audio
    line_wps: float = 3.0  # interviewer speaking rate
    min_line_s: float = 5.0  # floor for lines of 4+ words (the fake LM's lines are short)
    transcript_every_s: float = 1.0  # an output_transcription chunk about once a second
    answer_wps: float = 2.6  # words in the input transcription per second of speech
    vad_rms: float = 0.01  # mic RMS (0..1) counted as speech
    vad_start_ms: int = 60  # this much speech starts an utterance
    vad_silence_ms: int = 2000  # end of speech after this much silence (VAD_SILENCE_MS)
    connect_s: float = 0.3  # websocket + setup round trip

    @classmethod
    def from_env(cls, *, vad_silence_ms: int | None = None) -> FakeConfig:
        cfg = cls()
        if vad_silence_ms is not None:
            cfg.vad_silence_ms = vad_silence_ms
        for f in fields(cls):
            raw = os.environ.get(f"LOAD_{f.name.upper()}")
            if raw:
                setattr(cfg, f.name, type(getattr(cfg, f.name))(raw))
        return cfg


class Voice:
    """The interviewer's audio: a voice clip at 24 kHz, pre-encoded once as Live's wire messages
    (serverContent.modelTurn inlineData, base64), one per chunk, played in a loop. Encoding is
    Google's side of the wire, so it is done here, outside the measured path."""

    def __init__(self, path: str | None, chunk_ms: int) -> None:
        pcm = _load_24k(Path(path)) if path else _synthetic_speech(20.0)
        self.source = path or "synthetic"
        step = chunk_ms * OUT_BYTES_PER_MS
        self.messages: list[bytes] = []
        for i in range(0, len(pcm) - step + 1, step):
            b64 = base64.b64encode(pcm[i : i + step]).decode()
            msg = {
                "serverContent": {
                    "modelTurn": {
                        "parts": [{"inlineData": {"mimeType": "audio/pcm;rate=24000", "data": b64}}]
                    }
                }
            }
            self.messages.append(json.dumps(msg).encode())
        self.seconds = len(self.messages) * chunk_ms / 1000


def _load_24k(path: Path) -> bytes:
    with wave.open(str(path)) as w:
        if w.getsampwidth() != 2 or w.getnchannels() != 1:
            raise ValueError(f"{path}: need 16-bit mono WAV")
        rate, data = w.getframerate(), w.readframes(w.getnframes())
    if rate == OUT_RATE:
        return data
    from av import AudioFrame, AudioResampler  # in the image (aiortc depends on it)

    rs = AudioResampler(format="s16", layout="mono", rate=OUT_RATE)
    out = bytearray()
    n = len(data) // 2
    frame = AudioFrame(format="s16", layout="mono", samples=n)
    frame.planes[0].update(data[: n * 2])
    frame.sample_rate = rate
    for f in [*rs.resample(frame), *rs.resample(None)]:
        out.extend(bytes(f.planes[0])[: f.samples * 2])
    return bytes(out)


def _synthetic_speech(seconds: float) -> bytes:
    """Noise shaped like speech (syllables at ~4 Hz, pauses between phrases) when no clip is
    given: not constant bytes, so Opus does real work."""
    rng = random.Random(57)
    n = int(seconds * OUT_RATE)
    out = array("h")
    for i in range(n):
        t = i / OUT_RATE
        phrase = 0.0 if (t % 3.0) > 2.4 else 1.0
        env = phrase * max(0.0, math.sin(2 * math.pi * 4 * t)) ** 2
        out.append(int(env * rng.gauss(0, 6000)) if env else 0)
    return out.tobytes()


def _rms(pcm: bytes) -> float:
    n = len(pcm) // 2
    if n == 0:
        return 0.0
    samples = array("h")
    samples.frombytes(pcm[: n * 2])
    s = samples[::4]
    return math.sqrt(sum(x * x for x in s) / len(s)) / 32768.0


class _Lazy:
    """Formats a frame like websockets does, only if a handler ever emits the record."""

    def __init__(self, data: bytes) -> None:
        self.data = data

    def __str__(self) -> str:
        return self.data[:75].decode(errors="replace") + ("..." if len(self.data) > 75 else "")


class LoadLiveSession:
    """One fake Live connection. The public methods are what `LiveSessionLike` needs."""

    _ids = itertools.count(1)
    open_sessions = 0

    def __init__(self, cfg: FakeConfig, voice: Voice, *, seed: int) -> None:
        self.cfg = cfg
        self.voice = voice
        self.n = next(self._ids)
        self._rng = random.Random(seed)
        self._down: asyncio.Queue[bytes | None] = asyncio.Queue()
        self._tasks: set[asyncio.Task[None]] = set()
        self._speaking: asyncio.Task[None] | None = None
        self._calls = itertools.count(1)
        self._voice_pos = self._rng.randrange(len(voice.messages))
        self._wire_debug = _WIRE.isEnabledFor(logging.DEBUG)
        self.closed = False
        # VAD state, in milliseconds of mic audio
        self._run_ms = 0.0  # consecutive speech before an utterance starts
        self._in_speech = False
        self._utt_ms = 0.0  # utterance length up to its last speech chunk
        self._silence_ms = 0.0
        self.stats = {"up_msgs": 0, "up_bytes": 0, "down_msgs": 0, "lines": 0, "utterances": 0}

    # ---- the client side, as google-genai 2.33 does it --------------------------------------
    def _wire_send(self, payload: str) -> None:
        self.stats["up_msgs"] += 1
        self.stats["up_bytes"] += len(payload)
        if self._wire_debug:
            _WIRE.debug("> TEXT %s [%d bytes]", _Lazy(payload.encode()), len(payload))

    async def send_realtime_input(
        self, *, audio: types.Blob | None = None, audio_stream_end: bool | None = None
    ) -> None:
        kwargs: dict[str, Any] = {}
        if audio is not None:
            kwargs["audio"] = audio
        if audio_stream_end is not None:
            kwargs["audio_stream_end"] = audio_stream_end
        realtime_input = types.LiveSendRealtimeInputParameters.model_validate(kwargs)
        d = live_converters._LiveSendRealtimeInputParameters_to_vertex(from_object=realtime_input)
        d = _common.convert_to_dict(d)
        d = _common.encode_unserializable_types(d)
        self._wire_send(json.dumps({"realtime_input": d}))
        # Live's side: the decoded audio, not the JSON (decoding is Google's cost)
        if audio_stream_end:
            self._end_utterance("audio_stream_end")
        elif audio is not None and audio.data:
            self._on_mic(audio.data)

    async def send_client_content(self, *, turns: Any, turn_complete: bool = True) -> None:
        content = gt.t_client_content(turns, turn_complete).model_dump(
            mode="json", exclude_none=True
        )
        self._wire_send(
            json.dumps({"client_content": _common.convert_to_dict(content, convert_keys=True)})
        )
        if turn_complete:
            self._spawn(self._tool_call_after(self.cfg.text_to_tool_s))

    async def send_tool_response(self, *, function_responses: list[types.FunctionResponse]) -> None:
        tool_response = gt.t_tool_response(function_responses)
        d = _common.convert_to_dict(tool_response, convert_keys=True)
        d = _common.encode_unserializable_types(d)
        self._wire_send(json.dumps({"tool_response": d}))
        for fr in function_responses:
            resp = fr.response or {}
            say = str(resp.get("say") or "")
            if say:
                prev = self._speaking
                self._speaking = self._spawn(self._speak(say, prev))

    async def receive(self) -> AsyncIterator[types.LiveServerMessage]:
        """google-genai's `receive()`: ends after a turn_complete; ends without yielding when the
        connection is closed."""
        while (result := await self._receive_one()) is not None:
            if _is_interaction_complete(result.server_content):
                yield result
                break
            yield result

    async def _receive_one(self) -> types.LiveServerMessage | None:
        raw = await self._down.get()
        if raw is None:
            self._down.put_nowait(None)  # stays closed for the next receive()
            return None
        if self._wire_debug:
            _WIRE.debug("< TEXT %s [%d bytes]", _Lazy(raw), len(raw))
        parameter_model = types.LiveServerMessage()
        response = json.loads(raw)
        response_dict = live_converters._LiveServerMessage_from_vertex(response)
        return types.LiveServerMessage._from_response(
            response=response_dict, kwargs=parameter_model.model_dump()
        )

    async def close(self) -> None:
        self.shutdown()

    def shutdown(self) -> None:
        if self.closed:
            return
        self.closed = True
        for t in list(self._tasks):
            t.cancel()
        self._down.put_nowait(None)

    # ---- Live's side --------------------------------------------------------------------------
    def _spawn(self, coro: Any) -> asyncio.Task[None]:
        task: asyncio.Task[None] = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    def _emit(self, msg: dict[str, Any] | bytes) -> None:
        if self.closed:
            return
        self.stats["down_msgs"] += 1
        self._down.put_nowait(msg if isinstance(msg, bytes) else json.dumps(msg).encode())

    def _emit_tool_call(self) -> None:
        call_id = f"load{self.n}_{next(self._calls)}"
        self._emit(
            {"toolCall": {"functionCalls": [{"id": call_id, "name": "next_line", "args": {}}]}}
        )
        self._emit({"serverContent": {"turnComplete": True}})
        self._emit({"sessionResumptionUpdate": {"newHandle": f"load-{self.n}", "resumable": True}})

    async def _tool_call_after(self, delay: float) -> None:
        await asyncio.sleep(delay)
        self._emit_tool_call()

    async def _speak(self, say: str, prev: asyncio.Task[None] | None) -> None:
        if prev is not None and not prev.done():
            with contextlib.suppress(asyncio.CancelledError):
                await prev  # WHEN_IDLE: the new line follows the one being spoken
        cfg = self.cfg
        await asyncio.sleep(cfg.response_to_audio_s)
        words = say.split()
        seconds = len(words) / cfg.line_wps
        if len(words) >= 4:
            seconds = max(seconds, cfg.min_line_s)
        n = max(1, round(seconds * 1000 / cfg.chunk_ms))
        k = max(1, min(len(words), round(seconds / cfg.transcript_every_s)))
        first = min(3, len(words))
        rest = words[first:]
        groups = [words[:first]] + [
            rest[i * len(rest) // max(1, k - 1) : (i + 1) * len(rest) // max(1, k - 1)]
            for i in range(max(1, k - 1))
        ]
        due = {0: 0} | {i: i * n // len(groups) for i in range(1, len(groups))}
        g = 0
        self.stats["lines"] += 1
        loop = asyncio.get_running_loop()
        t0 = loop.time()
        step = cfg.chunk_ms / 1000 / cfg.speed
        for i in range(n):
            while g < len(groups) and due[g] <= i:
                if groups[g]:
                    text = (" " if g else "") + " ".join(groups[g])
                    self._emit({"serverContent": {"outputTranscription": {"text": text}}})
                g += 1
            self._emit(self.voice.messages[self._voice_pos])
            self._voice_pos = (self._voice_pos + 1) % len(self.voice.messages)
            delay = t0 + (i + 1) * step - loop.time()
            if delay > 0:
                await asyncio.sleep(delay)
        for grp in groups[g:]:
            if grp:
                self._emit(
                    {"serverContent": {"outputTranscription": {"text": " " + " ".join(grp)}}}
                )
        self._emit({"serverContent": {"generationComplete": True}})
        self._emit({"serverContent": {"turnComplete": True}})

    def _on_mic(self, pcm: bytes) -> None:
        ms = len(pcm) / IN_BYTES_PER_MS
        speech = _rms(pcm) >= self.cfg.vad_rms
        if not self._in_speech:
            self._run_ms = self._run_ms + ms if speech else 0.0
            if self._run_ms >= self.cfg.vad_start_ms:
                self._in_speech = True
                self._utt_ms, self._silence_ms = self._run_ms, 0.0
                if self._speaking is not None and not self._speaking.done():
                    self._speaking.cancel()
                    self._emit({"serverContent": {"interrupted": True}})
                    log.info("fake live %d: speech while speaking → interrupted", self.n)
            return
        if speech:
            self._utt_ms += self._silence_ms + ms
            self._silence_ms = 0.0
            return
        self._silence_ms += ms
        if self._silence_ms >= self.cfg.vad_silence_ms:
            self._end_utterance("silence")

    def _end_utterance(self, why: str) -> None:
        if not self._in_speech:
            return
        self._in_speech = False
        self._run_ms = 0.0
        seconds = self._utt_ms / 1000
        n = max(3, round(seconds * self.cfg.answer_wps))
        start = self._rng.randrange(len(ANSWER_TEXT))
        text = " ".join(ANSWER_TEXT[(start + i) % len(ANSWER_TEXT)] for i in range(n))
        self.stats["utterances"] += 1
        log.info(
            "fake live %d: end of speech (%s) after %.1fs → transcript of %d words",
            self.n,
            why,
            seconds,
            n,
        )
        text = text[0].upper() + text[1:] + "."
        self._emit({"serverContent": {"inputTranscription": {"text": text}}})
        self._spawn(self._tool_call_after(self.cfg.eos_to_tool_s))


def make_connect(cfg: FakeConfig, voice: Voice) -> Callable[[dict[str, Any]], Any]:
    """The `connect(config)` LiveBridge takes: validates the config as the SDK does, then
    yields a LoadLiveSession."""

    @asynccontextmanager
    async def connect(config: dict[str, Any]) -> AsyncIterator[LoadLiveSession]:
        setup = types.LiveConnectConfig(**config)  # what default_connect hands the SDK
        json.dumps({"setup": setup.model_dump(mode="json", exclude_none=True)})
        await asyncio.sleep(cfg.connect_s)
        session = LoadLiveSession(cfg, voice, seed=random.randrange(1 << 30))
        LoadLiveSession.open_sessions += 1
        log.info(
            "fake live %d connected (open=%d, chunk=%dms x%.2f, voice=%s)",
            session.n,
            LoadLiveSession.open_sessions,
            cfg.chunk_ms,
            cfg.speed,
            voice.source,
        )
        try:
            yield session
        finally:
            session.shutdown()
            LoadLiveSession.open_sessions -= 1
            log.info("fake live %d closed %s", session.n, session.stats)

    return connect
