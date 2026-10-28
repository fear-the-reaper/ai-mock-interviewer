"""The Live bridge: one Gemini Live session per interview.

Relays mic audio up and interviewer audio down, keeps the per-answer buffer, forwards
`interrupted`, stores the session-resumption handle for reconnects, and enforces the output
gate: within a Live turn, audio reaches the browser only after Live has called `next_line`
in that turn. The bridge never decides what to say; it puts `ToolCall` on `call.inbox` and
the Brain loop answers through `send_tool_response`.

AMI-29: approved audio is either the Brain's line or an acknowledgement ("Thank you.") Live
speaks while the Brain decides. A turn that forwarded audio before the line was sent is an
acknowledgement turn, including any of its audio after the line went out (Live speaks a
response in a later turn). Only the turn that carries the line moves THINKING→SAYING, emits
SpeechStarted, and reports `TurnComplete(delivered=True)`; an acknowledgement turn's end
changes neither the state nor the inactivity clock.
"""

from __future__ import annotations

import asyncio
import contextlib
import difflib
import re
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any, Protocol

from google import genai
from google.genai import types

from app.call import (
    END_OF_ANSWER,
    Call,
    InputTranscript,
    LiveError,
    MicActivity,
    SpeechStarted,
    ToolCall,
    TurnComplete,
    pcm16_rms,
)
from app.config import Settings
from app.gcp import credentials_async
from app.live.prompt import voice_prompt
from app.live.tools import is_next_line, next_line_response, tools_config
from app.log import get_logger

log = get_logger("live")

IN_MIME = "audio/pcm;rate=16000"
OUT_BYTES_PER_S = 24_000 * 2  # 24 kHz, 16-bit mono
ACK_MAX_BYTES = 2 * OUT_BYTES_PER_S  # "an acknowledgement under two seconds"
REPROMPT_TEXT = "Call next_line now."
SILENT_TEXT = "[silent 60s]"
BEGIN_TEXT = "Begin."
FEEDBACK_READY_TEXT = "[feedback ready]"  # AMI-30: the analysis is done; Live calls next_line
MAX_RECONNECTS = 3
FIDELITY_WARN_BELOW = 0.8


class LiveSessionLike(Protocol):
    async def send_realtime_input(
        self, *, audio: types.Blob | None = None, audio_stream_end: bool | None = None
    ) -> None: ...
    async def send_client_content(self, *, turns: Any, turn_complete: bool = True) -> None: ...
    async def send_tool_response(
        self, *, function_responses: list[types.FunctionResponse]
    ) -> None: ...
    def receive(self) -> AsyncIterator[Any]: ...


# connect(config) -> async context manager yielding a LiveSessionLike
ConnectFn = Callable[[dict[str, Any]], Any]


def build_config(
    settings: Settings, resume_handle: str | None = None, persona: str | None = None
) -> dict[str, Any]:
    """Exactly the overview's Live 'Setup' block, plus the resumption handle on reconnect and
    (voice-v3, AMI-38) the interviewer persona in the system instruction."""
    return {
        "response_modalities": ["AUDIO"],
        "input_audio_transcription": {},
        "output_audio_transcription": {},
        "session_resumption": {} if resume_handle is None else {"handle": resume_handle},
        "context_window_compression": {"sliding_window": {}},
        "realtime_input_config": {
            "automatic_activity_detection": {
                "end_of_speech_sensitivity": "END_SENSITIVITY_LOW",
                "silence_duration_ms": settings.VAD_SILENCE_MS,
                "prefix_padding_ms": 300,
            }
        },
        "tools": tools_config(blocking=settings.NEXT_LINE_BLOCKING),
        "system_instruction": voice_prompt(settings.VOICE_PROMPT, persona),
    }


def default_connect(settings: Settings) -> ConnectFn:
    clients: list[genai.Client] = []  # built on first connect, off the event loop

    @asynccontextmanager
    async def connect(config: dict[str, Any]) -> AsyncIterator[LiveSessionLike]:
        if settings.LM_FAKE and not settings.ALLOW_REAL_MODEL_CALLS:
            # Test mode: nothing may reach Vertex without the owner's explicit flag, and Live
            # has no fake (e2e, mic client and dev room under LM_FAKE=1).
            raise RuntimeError(
                "Live refused: LM_FAKE=1 and ALLOW_REAL_MODEL_CALLS is not set (real Gemini "
                "Live calls in test mode need the owner's explicit ALLOW_REAL_MODEL_CALLS=1)"
            )
        if not clients:
            creds = await credentials_async()  # never blocks the loop; shares the warm-up's
            clients.append(
                genai.Client(
                    vertexai=True,
                    project=settings.GOOGLE_CLOUD_PROJECT,
                    location=settings.GOOGLE_CLOUD_LOCATION,
                    credentials=creds,
                )
            )
        client = clients[0]
        log.info(
            "connecting model=%s project=%s", settings.LIVE_MODEL, settings.GOOGLE_CLOUD_PROJECT
        )
        async with client.aio.live.connect(
            model=settings.LIVE_MODEL, config=types.LiveConnectConfig(**config)
        ) as session:
            log.info("connected")
            yield session

    return connect


_ws = re.compile(r"[^a-z0-9 ]+")


def _norm(s: str) -> str:
    return " ".join(_ws.sub(" ", s.lower()).split())


def _bare_ack(text: str) -> bool:
    """A short acknowledgement ("Thank you.", "Okay, sure.") rather than a question."""
    return "?" not in text and len(text.split()) <= 4


def _line_prefix(say: str, heard: str) -> bool:
    """BUGS.md #11 / AMI-31: whether Live's output transcript is the start of the line, of any
    length (an interruption, a turn cut short or the first transcript chunk leaves only its
    first words), or starts with the whole line. Normalised; compared over the shorter length,
    so the last word heard may be cut off."""
    s, h = _norm(say), _norm(heard)
    if not s or not h:
        return False
    n = min(len(s), len(h))
    return difflib.SequenceMatcher(None, s[:n], h[:n]).ratio() >= 0.8


_SENTENCE = re.compile(r"(.+?[.!,;])(?:\s+|$)", re.S)
# Words of a bare acknowledgement Live may say before the line ("Thank you.", "Okay, got it.").
_ACK_WORDS = frozenset(
    "thank thanks you ok okay got it great sure alright all right understood i see mm hmm mhm "
    "yes yeah good perfect noted that makes sense".split()
)


def _placeholder(text: str) -> bool:
    """AMI-31: Live voicing a placeholder instead of words: `<no speech detected>`, `{pause}` or
    anything in angle brackets."""
    t = text.strip().lstrip("\"'")
    return t.startswith("<") or t.startswith("{") or bool(re.search(r"<[^>]*>?", t))


def _is_ack(text: str) -> bool:
    words = _norm(text).split()
    return 0 < len(words) <= 4 and "?" not in text and all(w in _ACK_WORDS for w in words)


def _ack_tails(text: str) -> list[str]:
    """The text, then the text after one and after two leading bare acknowledgements."""
    rest = text.strip()
    tails = [rest]
    for _ in range(2):
        m = _SENTENCE.match(rest)
        if m is None or not _is_ack(m.group(1)):
            break
        rest = rest[m.end() :].strip()
        tails.append(rest)
    return tails


def line_verdict(say: str, heard: str) -> str | None:
    """AMI-31: what Live's transcript so far says about audio that should be `say`.

    "line": the start of `say` (normalised prefix), possibly after a leading bare
    acknowledgement; "ack": only an acknowledgement so far ("Thank you."); "drop": a placeholder
    (`<no speech detected>`) or something else; None: no transcript yet.
    """
    if not heard.strip():
        return None
    if _placeholder(heard):
        return "drop"
    tails = _ack_tails(heard)
    if any(c and (_line_prefix(say, c) or _line_matches(say, c)) for c in tails):
        return "line"
    if tails[-1] == "" or _is_ack(tails[-1]):
        return "ack"
    return "drop"


def _repeated(say: str, heard: str) -> bool:
    """The line's opening heard a second time in one turn: Live rendering it twice."""
    s, h = _norm(say), _norm(heard)
    words = s.split()
    if len(words) < 6:
        return False
    opening = " ".join(words[:4])
    first = h.find(opening)
    return first >= 0 and h.find(opening, first + len(s) // 2) >= 0


def _line_matches(say: str, heard: str) -> bool:
    """Whether Live's output transcript contains the line (whole, or as its tail after an
    acknowledgement spoken in the same turn)."""
    s, h = _norm(say), _norm(heard)
    if not s or not h:
        return False
    if difflib.SequenceMatcher(None, s, h).ratio() >= 0.6:
        return True
    return difflib.SequenceMatcher(None, s, h[-len(s) :]).ratio() >= 0.8


def _fmt(v: float | None) -> str:
    return "-" if v is None else f"{v:.0f}" if v > 1 else f"{v:.2f}"


class TurnState:
    def __init__(self, index: int, *, approved: bool = False) -> None:
        self.index = index
        self.tool_called = False  # next_line was called in this turn
        self.approved = approved  # audio may be forwarded: called here, or carried from last turn
        self.ack_audio = False  # forwarded audio before the line was sent: acknowledgement turn
        self.delivered = False  # this turn started speaking the Brain's line (AMI-29)
        self.response_spoken = False  # audio forwarded after this turn's latest response
        # BUGS.md #8: whether a sent line was still due when this turn's first output arrived
        # (None: no output yet). An acknowledgement that began before the line went out is False.
        self.line_due_at_start: bool | None = None
        # BUGS.md #11: the line's turn ended, not interrupted, after only its first words.
        self.partial_line = False
        # AMI-31 transcript gate: None (nothing decided), "line" (confirmed), "unchecked" (the
        # hold cap passed with no transcript), "ack" (a leading acknowledgement; the line must
        # follow), "drop" (placeholder or not the line: the rest of the turn is dropped).
        self.gate: str | None = None
        self.line_held = bytearray()  # the line's first audio, held until the transcript shows it
        self.hold_since: float | None = None
        self.hold_ms: float | None = None
        self.eos_measured = False  # this turn's tool call measured eos→tool_call (not carried)
        self.had_audio = False
        self.held = bytearray()  # pre-tool-call audio (candidate acknowledgement)
        self.overflow = False  # pre-tool-call audio exceeded ACK_MAX_BYTES → drop the rest
        self.output_transcript: list[str] = []
        self.said: str | None = None  # the line this turn speaks (fidelity check)
        self.eos_to_tool_ms: float | None = None
        self.brain_ms: float | None = None
        self.response_to_audio_ms: float | None = None  # tool_response → first forwarded audio
        self.forwarded_bytes = 0
        self.dropped_bytes = 0


class LiveBridge:
    # AMI-29: TurnComplete.delivered and SpeechStarted mark the turn that carries the line, so the
    # loop can ignore an acknowledgement turn's end and its playback_done.
    reports_delivery = True

    def __init__(
        self,
        call: Call,
        settings: Settings,
        *,
        connect: ConnectFn | None = None,
        now: Callable[[], float] = time.monotonic,
    ) -> None:
        self.call = call
        self.settings = settings
        self._connect = connect or default_connect(settings)
        self._now = now
        self.connected = asyncio.Event()
        self.resume_handle: str | None = None
        self.off_script_turns = 0
        self.turn_log: list[dict[str, Any]] = []
        self._turn = TurnState(0)
        self._pending_nudge = False
        self.gated_drops = 0  # AMI-31: turns whose audio the transcript gate dropped
        self.done_answering = 0  # AMI-40: "Done answering" presses forwarded to Live
        # AMI-31 metric: eos→tool_call counts once per candidate utterance; duplicate calls and
        # calls after a system text ("[feedback ready]", re-prompts, nudges) are not measured.
        self._eos_open = False
        self._last_speech_at: float | None = None
        self._tool_call_at: float | None = None
        self._response_at: float | None = None
        self._response_sent = False  # the latest next_line call has been answered
        # The latest non-empty line sent and not yet started (AMI-29). An empty `say` (a
        # duplicate call answered with silence, a cough) never replaces or clears it.
        self._line_pending: str | None = None
        self._line_sent_at: float | None = None
        self._reprompted = False  # "Call next_line now." already sent this candidate turn
        self._session: LiveSessionLike | None = None
        self._closing = asyncio.Event()
        self._begun = False  # 'Begin.' sent: mic audio before that is discarded
        self._discarded_pre_begin = 0  # bytes of mic audio dropped before 'Begin.'

    # ---- lifecycle -----------------------------------------------------------
    async def run(self) -> None:
        attempts = 0
        while not self._closing.is_set():
            try:
                async with self._connect(
                    build_config(self.settings, self.resume_handle, self.call.persona)
                ) as session:
                    self._session = session
                    self.connected.set()
                    attempts = 0
                    await self._run_session(session)
                    return  # receive loop ended cleanly
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001  connection dropped / server error
                self.connected.clear()
                if self._closing.is_set():
                    log.info("session closed by us (%s)", type(exc).__name__)
                    return
                attempts += 1
                if self.resume_handle and attempts <= MAX_RECONNECTS and not self._closing.is_set():
                    log.warning(
                        "reconnecting (%d/%d) with resumption handle: %s",
                        attempts,
                        MAX_RECONNECTS,
                        exc,
                    )
                    await asyncio.sleep(0.5 * attempts)
                    continue
                log.error("session failed: %r", exc)
                await self.call.inbox.put(LiveError(exc))
                return

    async def _run_session(self, session: LiveSessionLike) -> None:
        mic = asyncio.create_task(self._pump_mic(session), name="live-mic")
        try:
            await self._receive(session)
        finally:
            mic.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await mic

    async def close(self) -> None:
        """Stop after the current message; the route's TaskGroup cancels run() if it lingers."""
        self._closing.set()
        s = self._session
        if s is not None and hasattr(s, "close"):
            with contextlib.suppress(Exception):
                await s.close()  # type: ignore[attr-defined]
        log.info(
            "closed off_script_total=%d gated_drops=%d turns=%d",
            self.off_script_turns,
            self.gated_drops,
            len(self.turn_log),
        )

    # ---- outbound ------------------------------------------------------------
    async def send_text(self, text: str) -> None:
        """'Begin.', '[silent 60s]', 'Call next_line now.'"""
        if text == SILENT_TEXT:
            self._pending_nudge = True
        if text == BEGIN_TEXT:
            # Mic audio queued while Live was connecting is not part of any answer: drop it.
            dropped = 0
            while not self.call.to_live.empty():
                dropped += len(self.call.to_live.get_nowait())
            if dropped:
                log.info(
                    "discarded %.1fs of mic audio that arrived before 'Begin.'", dropped / 32000
                )
            self._begun = True
        assert self._session is not None
        self._eos_open = False  # a call after this text is system-triggered
        log.info("send text turn %r", text)
        await self._session.send_client_content(
            turns=[types.Content(role="user", parts=[types.Part(text=text)])], turn_complete=True
        )

    async def send_tool_response(self, call_id: str, say: str, end: bool) -> None:
        t = self._turn
        if say:
            self._line_pending = say
            self._line_sent_at = self._now()
        self._response_sent = True
        self._response_at = self._now()
        if self._tool_call_at is not None:
            t.brain_ms = (self._now() - self._tool_call_at) * 1000
        assert self._session is not None
        log.info(
            "turn=%d tool_response id=%s end=%s brain=%sms say=%r",
            t.index,
            call_id,
            end,
            _fmt(t.brain_ms),
            say,
        )
        await self._session.send_tool_response(
            function_responses=[
                next_line_response(call_id, say, end, blocking=self.settings.NEXT_LINE_BLOCKING)
            ]
        )

    # ---- mic → Live ----------------------------------------------------------
    async def _end_of_answer(self, session: LiveSessionLike) -> None:
        """AMI-40 "Done answering": end the candidate's turn now instead of waiting for Live's
        end-of-speech silence (the audio before the click has been sent already)."""
        if not self._begun:
            log.info("done_answering before 'Begin.': ignored")
            return
        self.done_answering += 1
        log.info(
            "done_answering (%d): the candidate ended the turn → Live audio_stream_end",
            self.done_answering,
        )
        await session.send_realtime_input(audio_stream_end=True)

    async def _pump_mic(self, session: LiveSessionLike) -> None:
        while True:
            chunk = await self.call.to_live.get()
            if chunk is END_OF_ANSWER:
                await self._end_of_answer(session)
                continue
            if not chunk:
                continue
            if not self._begun:
                # Queued while Live was still connecting: not part of any answer.
                self._discarded_pre_begin += len(chunk)
                continue
            if self._discarded_pre_begin:
                log.info(
                    "discarded %.1fs of mic audio that arrived before 'Begin.'",
                    self._discarded_pre_begin / 32000,
                )
                self._discarded_pre_begin = 0
            # The copy kept for Check/Flow/grading; capped as a safety net.
            if self.call.append_answer(chunk, int(self.settings.ANSWER_BUFFER_MAX_S * 32000)):
                log.warning(
                    "answer buffer over %.0fs; keeping only the most recent audio",
                    self.settings.ANSWER_BUFFER_MAX_S,
                )
            rms = self.call.mic_activity(chunk, self.settings.MIC_ENERGY_THRESHOLD, self._now())
            if rms is not None:
                # Live transcribes only at the end of an utterance; raw energy keeps the
                # inactivity clock honest during a long answer (e2e bug 3).
                log.debug("mic energy rms=%.3f → MicActivity (clock reset)", rms)
                await self.call.inbox.put(MicActivity(at=self._now(), rms=rms))
            log.debug(
                "process user audio chunk: %d bytes → Live (buffer=%.1fs state=%s rms=%.3f)",
                len(chunk),
                len(self.call.answer_buffer) / 32000,
                self.call.state,
                rms if rms is not None else pcm16_rms(chunk),
            )
            if line := self.call.live_sent(len(chunk)):
                log.info(line)
            if self.call.mic_echo_suspected():
                log.warning(
                    "mic audio for > 1 s while SAYING: possible echo, candidate without "
                    "headphones, or an interruption"
                )
            await session.send_realtime_input(audio=types.Blob(data=chunk, mime_type=IN_MIME))

    # ---- Live → us -----------------------------------------------------------
    async def _receive(self, session: LiveSessionLike) -> None:
        """Consume server messages for the whole session.

        The SDK's `session.receive()` generator ends after every `turn_complete`, so one
        `async for` covers only one model turn. Keep re-entering it until we are closing or
        the connection yields nothing more (closed). Found on the first real Live run: the
        bridge hung up right after the first tool response, so the greeting was never spoken.
        """
        while not self._closing.is_set():
            if not await self._receive_turn(session):
                return

    async def _receive_turn(self, session: LiveSessionLike) -> bool:
        """One pass over `session.receive()`.

        Returns True when the pass ended because a turn ended (turn_complete / interrupted), so
        the caller should re-enter; False when the generator ended for any other reason, which
        means the connection is gone.
        """
        ended_turn = False
        async for msg in session.receive():
            if self._closing.is_set():
                return False
            tc = getattr(msg, "tool_call", None)
            if tc is not None and getattr(tc, "function_calls", None):
                for fc in tc.function_calls:
                    log.debug("toolCall name=%s id=%s", getattr(fc, "name", None), fc.id)
                    if is_next_line(fc):
                        await self._on_tool_call(fc.id)
                continue
            upd = getattr(msg, "session_resumption_update", None)
            if upd is not None and getattr(upd, "resumable", False) and upd.new_handle:
                self.resume_handle = upd.new_handle
                log.debug("session_resumption_update handle stored")
            if getattr(msg, "go_away", None) is not None:
                log.warning(
                    "go_away received; will reconnect with handle=%s", bool(self.resume_handle)
                )
            sc = getattr(msg, "server_content", None)
            if sc is None:
                continue
            it = getattr(sc, "input_transcription", None)
            if it is not None and getattr(it, "text", None):
                self._last_speech_at = self._now()
                self._eos_open = True
                self._reprompted = False  # a new candidate turn: the re-prompt budget resets
                if self._turn.approved and not self._turn.tool_called:
                    # carried approval must not outlive the candidate's next answer
                    log.debug("gate: turn=%d carried approval cleared", self._turn.index)
                    self._turn.approved = False
                log.debug("input_transcription at=%.3f %r", self._last_speech_at, it.text)
                log.info('heard user: "%s"', it.text.strip())
                await self.call.inbox.put(InputTranscript(text=it.text, at=self._last_speech_at))
            ot = getattr(sc, "output_transcription", None)
            if ot is not None and getattr(ot, "text", None):
                log.debug("output_transcription %r", ot.text)
                self._turn.output_transcript.append(ot.text)
                if self._turn.line_due_at_start is None:
                    self._turn.line_due_at_start = self._line_pending is not None
                await self._on_output_transcript(self._turn)
            if getattr(sc, "interrupted", False):
                log.debug("interrupted turn=%d", self._turn.index)
                if self._turn.forwarded_bytes > 0:
                    # The browser is playing this turn's audio: flush it (rtc: server-side).
                    self.call.set_state("listening", turn=self._turn.index, reason="interrupted")
                    self.call.flush_audio()
                    await self.call.to_client.put({"event": "interrupted"})
                else:
                    # Nothing of this turn reached the browser (off-script audio was dropped
                    # server-side): a flush would clip the previous line still playing.
                    log.info(
                        "interrupted turn=%d had no forwarded audio; browser not flushed",
                        self._turn.index,
                    )
                await self._end_turn(session, interrupted=True)
                ended_turn = True
                continue
            mt = getattr(sc, "model_turn", None)
            if mt is not None:
                for part in getattr(mt, "parts", None) or []:
                    data = getattr(getattr(part, "inline_data", None), "data", None)
                    if data:
                        await self._gate(data)
            if getattr(sc, "turn_complete", False):
                await self._end_turn(session)
                ended_turn = True
        return ended_turn

    async def _on_tool_call(self, call_id: str) -> None:
        t = self._turn
        now = self._now()
        prior = self.call.state  # the loop's next_line handler branches on this
        self.call.set_state("thinking", reason="next_line", turn=t.index)
        t.tool_called = True
        t.approved = True
        t.response_spoken = False  # approval is per response: the new one has not been rendered
        self._response_sent = False
        self._response_at = None
        self._reprompted = False
        self._tool_call_at = now
        nudge, self._pending_nudge = self._pending_nudge, False
        eos_ms: float | None = None
        if self._eos_open and not nudge and self._last_speech_at is not None:
            eos_ms = (now - self._last_speech_at) * 1000
            if not t.eos_measured:
                t.eos_to_tool_ms, t.eos_measured = eos_ms, True
        self._eos_open = False
        if t.held:  # the ≤2 s acknowledgement, now approved
            log.debug("gate: turn=%d releasing held ack %d bytes", t.index, len(t.held))
            t.forwarded_bytes += len(t.held)
            # An acknowledgement, not the line: the state stays THINKING (AMI-29).
            t.ack_audio = True
            await self.call.put_audio(bytes(t.held))
            t.held.clear()
        log.info(
            "turn=%d next_line called id=%s nudge=%s eos→tool_call=%sms%s",
            t.index,
            call_id,
            nudge,
            _fmt(eos_ms),
            "" if eos_ms is not None else " (not measured: duplicate or system-triggered call)",
        )
        await self.call.inbox.put(ToolCall(id=call_id, nudge=nudge, state=prior))

    async def _gate(self, data: bytes) -> None:
        """Output gate: forward only after next_line was called in this turn, and (AMI-31) the
        audio that should be the Brain's line only once Live's transcript shows it is."""
        t = self._turn
        t.had_audio = True
        if t.line_due_at_start is None:
            t.line_due_at_start = self._line_pending is not None
        if t.approved:
            if t.gate == "drop":
                t.dropped_bytes += len(data)
                log.debug("gate: turn=%d drop %d bytes (not the line)", t.index, len(data))
                return
            if (
                t.gate is None
                and not t.delivered
                and not t.ack_audio
                and self._line_pending is not None
            ):
                # The first audio of what should be the line: hold it until the transcript
                # (it arrives with the first audio in every recorded turn) confirms it.
                t.line_held.extend(data)
                if t.hold_since is None:
                    t.hold_since = self._now()
                if not await self._decide_hold(t):
                    log.debug("gate: turn=%d hold %d bytes for the transcript", t.index, len(data))
                return
            if not t.delivered and _placeholder("".join(t.output_transcript)):
                # A placeholder with no line pending (e.g. after an empty say): never forwarded.
                t.gate = "drop"
                t.dropped_bytes += len(data)
                self.gated_drops += 1
                log.warning(
                    "gate: turn=%d placeholder %r dropped (no line pending)",
                    t.index,
                    "".join(t.output_transcript).strip(),
                )
                return
            await self._forward(t, data)
            return
        if t.overflow:
            t.dropped_bytes += len(data)
            log.debug("gate: turn=%d drop %d bytes (overflow)", t.index, len(data))
            return
        t.held.extend(data)
        log.debug("gate: turn=%d hold %d bytes (held=%d)", t.index, len(data), len(t.held))
        if len(t.held) > ACK_MAX_BYTES:
            t.overflow = True
            t.dropped_bytes += len(t.held)
            t.held.clear()
            log.warning("gate: turn=%d dropped pre-tool audio over 2 s", t.index)

    async def _forward(self, t: TurnState, data: bytes) -> None:
        t.forwarded_bytes += len(data)
        if self._response_sent:
            t.response_spoken = True
        if not t.delivered and not t.ack_audio:
            # Audio before the line was sent (or after an empty `say`): Live's acknowledgement.
            # Not the line, so no state change and no SpeechStarted.
            t.ack_audio = True
            log.debug("gate: turn=%d acknowledgement audio (line not sent yet)", t.index)
        log.debug("gate: turn=%d forward %d bytes", t.index, len(data))
        await self.call.put_audio(data)

    async def _start_line(self, t: TurnState) -> None:
        """The Brain's line starts being spoken in this turn."""
        buffered = len(self.call.answer_buffer) / 32000
        self.call.clear_answer()
        log.info(
            "turn=%d interviewer starts speaking; answer buffer reset (dropped %.1fs)",
            t.index,
            buffered,
        )
        t.delivered = True
        t.said = self._line_pending
        self._line_pending = None
        self.call.set_state("saying", turn=t.index)
        if self._line_sent_at is not None:
            t.response_to_audio_ms = (self._now() - self._line_sent_at) * 1000
            log.debug(
                "gate: turn=%d first audio %.0fms after the tool response",
                t.index,
                t.response_to_audio_ms,
            )
        # The line is now being spoken: the loop commits its decision.
        await self.call.inbox.put(SpeechStarted(turn=t.index))

    async def _decide_hold(self, t: TurnState, *, at_end: bool = False) -> bool:
        """AMI-31: release or drop the held start of the line once the transcript shows what it
        is; after LIVE_GATE_HOLD_MS without one (or at the turn's end) forward it unchecked and
        check the transcript when it comes. Returns False while still holding."""
        heard = "".join(t.output_transcript).strip()
        verdict = line_verdict(self._line_pending or "", heard)
        if verdict is None:
            assert t.hold_since is not None
            if not at_end and (self._now() - t.hold_since) * 1000 < self.settings.LIVE_GATE_HOLD_MS:
                return False
            verdict = "unchecked"
        held = bytes(t.line_held)
        t.line_held.clear()
        t.hold_ms = (self._now() - (t.hold_since or self._now())) * 1000
        if verdict == "drop":
            t.gate = "drop"
            t.dropped_bytes += len(held)
            self.gated_drops += 1
            log.warning(
                "gate: turn=%d dropped after %.0fms hold: heard %r, not the line %r",
                t.index,
                t.hold_ms,
                heard,
                self._line_pending,
            )
            return True
        if verdict == "ack":
            t.gate = "ack"
            t.ack_audio = True
            log.info(
                "gate: turn=%d leading acknowledgement %r after %.0fms hold: forwarded, line due",
                t.index,
                heard,
                t.hold_ms,
            )
        else:
            t.gate = verdict
            await self._start_line(t)
            if verdict == "line":
                log.info(
                    "gate: turn=%d line confirmed by transcript %r after %.0fms hold",
                    t.index,
                    heard,
                    t.hold_ms,
                )
            else:
                log.warning(
                    "gate: turn=%d no transcript after %.0fms: line forwarded unchecked",
                    t.index,
                    t.hold_ms,
                )
        if held:
            await self._forward(t, held)
        return True

    async def _on_output_transcript(self, t: TurnState) -> None:
        """AMI-31: each transcript chunk arrives before (or with) its audio: decide a held line,
        follow a leading acknowledgement, check an unchecked line, catch a second rendering."""
        heard = "".join(t.output_transcript).strip()
        if t.gate is None and t.line_held:
            await self._decide_hold(t)
        elif t.gate == "ack" and self._line_pending is not None:
            v = line_verdict(self._line_pending, heard)
            if v == "line":
                t.gate = "line"
                log.info("gate: turn=%d the line follows the acknowledgement", t.index)
                await self._start_line(t)
            elif v == "drop":
                t.gate = "drop"
                self.gated_drops += 1
                log.warning(
                    "gate: turn=%d after the acknowledgement heard %r, not the line %r: rest "
                    "dropped",
                    t.index,
                    heard,
                    self._line_pending,
                )
        elif t.gate == "unchecked" and t.said:
            if line_verdict(t.said, heard) == "drop":
                t.gate = "drop"
                self.gated_drops += 1
                t.delivered = False
                self._line_pending, t.said = t.said, None
                self.call.set_state("thinking", turn=t.index, reason="not the line")
                log.warning(
                    "gate: turn=%d late transcript %r is not the line: rest dropped, line due",
                    t.index,
                    heard,
                )
            else:
                t.gate = "line"
                log.info("gate: turn=%d late transcript confirms the line", t.index)
        elif t.gate == "line" and t.said and _repeated(t.said, heard):
            t.gate = "drop"
            log.warning(
                "gate: turn=%d the line is being rendered a second time: rest dropped", t.index
            )

    async def _end_turn(self, session: LiveSessionLike, *, interrupted: bool = False) -> None:
        t = self._turn
        if t.line_held:
            if interrupted:
                # The candidate spoke before anything was released: nothing to play.
                t.dropped_bytes += len(t.line_held)
                t.line_held.clear()
                t.hold_ms = (self._now() - (t.hold_since or self._now())) * 1000
                log.info("gate: turn=%d interrupted during the hold: held audio dropped", t.index)
            else:
                await self._decide_hold(t, at_end=True)
        transcript = "".join(t.output_transcript).strip()
        fidelity: float | None = None
        delivered = t.delivered
        pending = self._line_pending
        if (
            not delivered
            and pending
            and t.gate != "drop"
            and t.forwarded_bytes > 0
            and _line_matches(pending, transcript)
        ):
            # The line followed an acknowledgement inside one Live turn: the transcript shows it.
            log.info(
                "turn=%d carried the pending line after an acknowledgement (matched by transcript)",
                t.index,
            )
            delivered = True
            t.said = pending
            self._line_pending = None
        short = (
            delivered
            and t.said
            and transcript
            and _bare_ack(transcript)
            and len(t.said.split()) > 4
            and difflib.SequenceMatcher(None, _norm(t.said), _norm(transcript)).ratio() < 0.5
        )
        if short and _line_prefix(t.said or "", transcript):
            # BUGS.md #11: the start of the line, not an acknowledgement. Interrupted: the line
            # counts as said and the candidate's speech is the next answer (not repeated).
            if interrupted:
                log.info(
                    "turn=%d interrupted after %r: the line counts as delivered",
                    t.index,
                    transcript,
                )
            else:
                t.partial_line = True
                log.warning(
                    "turn=%d ended after only the start of the line (heard %r): counted as "
                    "delivered; approval carries so the rest is not dropped",
                    t.index,
                    transcript,
                )
        elif short:
            # Live acknowledged in a fresh turn after the line went out; the line is still due.
            log.warning(
                "turn=%d heard %r, not the line %r: treated as an acknowledgement",
                t.index,
                transcript,
                t.said,
            )
            delivered = False
            self._line_pending = t.said
            if not interrupted:
                # The false start moved the state to SAYING; the line is still to come.
                self.call.set_state("thinking", turn=t.index, reason="not the line")
        if not delivered and t.ack_audio and (self._line_pending or not self._response_sent):
            log.info(
                "turn=%d acknowledgement %r ended while the line is pending: state and clock "
                "unchanged",
                t.index,
                transcript,
            )
        # Fidelity only for the turn that spoke the line: an acknowledgement is not the line.
        if delivered and t.said and transcript:
            fidelity = difflib.SequenceMatcher(None, _norm(t.said), _norm(transcript)).ratio()
            if fidelity < FIDELITY_WARN_BELOW:
                log.warning(
                    "fidelity: turn=%d ratio=%.2f say=%r heard=%r",
                    t.index,
                    fidelity,
                    t.said,
                    transcript,
                )
        forwarded_s = t.forwarded_bytes / OUT_BYTES_PER_S
        if delivered and t.said and forwarded_s < 0.1 * len(t.said.split()):
            log.warning(
                "turn=%d implausibly short audio: %.1fs forwarded for %d words %r (heard %r)",
                t.index,
                forwarded_s,
                len(t.said.split()),
                t.said,
                transcript,
            )
        # BUGS.md #8: a turn that began after the line was sent and did not carry it. Not the
        # turn holding the tool call (the line comes after it) and not an acknowledgement that
        # began before the line went out.
        missed = (
            not delivered
            and not interrupted
            and self._line_pending is not None
            and (t.gate == "drop" or (not t.tool_called and t.line_due_at_start is not False))
        )
        if missed:
            log.warning(
                "turn=%d ended without the pending line (heard %r): line still due",
                t.index,
                transcript,
            )
        off_script = t.had_audio and not t.approved
        if off_script:
            self.off_script_turns += 1
            t.dropped_bytes += len(t.held)
            t.held.clear()
            log.warning("off-script: turn=%d audio with no next_line call; discarded", t.index)
            if missed:
                log.info("off-script: turn=%d: the loop re-prompts for the pending line", t.index)
            elif not interrupted and not self._reprompted:
                self._reprompted = True
                self._eos_open = False  # the call that follows is system-triggered
                await session.send_client_content(
                    turns=[types.Content(role="user", parts=[types.Part(text=REPROMPT_TEXT)])],
                    turn_complete=True,
                )
            elif not interrupted:
                log.warning("off-script: turn=%d already re-prompted; staying silent", t.index)
        entry = {
            "turn": t.index,
            "interrupted": interrupted,
            "off_script": off_script,
            # measured once, on the turn whose call it was (carried copies are display only)
            "eos_to_tool_ms": t.eos_to_tool_ms if t.eos_measured else None,
            "brain_ms": t.brain_ms,
            "off_script_total": self.off_script_turns,
            "fidelity": fidelity,
            "say": t.said,
            "heard": transcript,
            "forwarded_bytes": t.forwarded_bytes,
            "forwarded_s": round(forwarded_s, 2),
            "dropped_bytes": t.dropped_bytes,
            "response_to_audio_ms": t.response_to_audio_ms,
            "delivered": delivered,
            "ack": t.ack_audio,
            "gate": t.gate,
            "hold_ms": None if t.hold_ms is None else round(t.hold_ms),
        }
        self.turn_log.append(entry)
        log.info(
            "turn=%d eos→tool_call=%sms brain=%sms ack=%s off_script=%d fidelity=%s "
            "forwarded=%.1fs dropped=%.1fs gate=%s hold=%sms%s",
            t.index,
            _fmt(t.eos_to_tool_ms),
            _fmt(t.brain_ms),
            int(t.ack_audio),
            self.off_script_turns,
            _fmt(fidelity),
            t.forwarded_bytes / OUT_BYTES_PER_S,
            t.dropped_bytes / OUT_BYTES_PER_S,
            t.gate or "-",
            _fmt(t.hold_ms),
            " interrupted" if interrupted else "",
        )
        await self.call.inbox.put(
            TurnComplete(
                output_transcript=transcript,
                spoke=t.forwarded_bytes > 0,
                turn=t.index,
                spoke_s=t.forwarded_bytes / OUT_BYTES_PER_S,
                delivered=delivered,
                interrupted=interrupted,
                missed_line=missed,
            )
        )
        if t.forwarded_bytes > 0 and not interrupted:
            # rtc: PlaybackDone(turn) once this audio has played; the loop ignores it unless
            # this turn carried the line (AMI-29).
            await self.call.end_audio_turn(t.index)
        # Live usually closes the turn that carried the tool call (or an acknowledgement) before
        # the response is rendered; the approval then belongs to the next turn, with the timings.
        # It carries while a line is still due (sent and not started), or while this turn's
        # latest response (an empty `say` included) has not been rendered yet.
        carry = (
            t.approved
            and not interrupted
            and (self._line_pending is not None or not t.response_spoken or t.partial_line)
        )
        nxt = TurnState(t.index + 1, approved=carry)
        if carry:
            nxt.eos_to_tool_ms = t.eos_to_tool_ms
            nxt.brain_ms = t.brain_ms
            log.debug("gate: turn=%d approval carried to turn=%d", t.index, nxt.index)
        else:
            self._tool_call_at = None
        self._turn = nxt
