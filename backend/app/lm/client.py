"""The only place the backend talks to Gemini Flash: one timed, retried, schema-validated call."""

from __future__ import annotations

import asyncio
import contextvars
import io
import random
import time
import wave
from dataclasses import dataclass
from typing import Any, cast

from google import genai
from google.genai import types
from pydantic import BaseModel

from app.config import get_settings
from app.gcp import credentials_async, warm_credentials
from app.log import get_logger

log = get_logger("lm")


class LMError(Exception):
    """Raised after the last retry; callers apply the document's fallbacks."""


@dataclass
class AudioPart:
    pcm16: bytes  # 16 kHz mono 16-bit little-endian
    rate: int = 16000

    @property
    def seconds(self) -> float:
        return len(self.pcm16) / (2 * self.rate)

    def to_wav(self) -> bytes:
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(self.rate)
            w.writeframes(self.pcm16)
        return buf.getvalue()


@dataclass
class LMTiming:
    ms: int  # wall time across all attempts
    attempts: int
    audio_s: float = 0.0
    # AMI-26: token usage of the successful attempt (None under LM_FAKE or when the SDK omits
    # it). Thought tokens are what the live-path thinking budget removes.
    prompt_tokens: int | None = None
    thought_tokens: int | None = None
    output_tokens: int | None = None
    model: str | None = None  # the model that answered (LM_FALLBACK_MODEL after rate limits)
    rate_limited: int = 0  # 429 responses during this call


# Per-interview rate-limit counters (the InterviewLoop starts them; tasks inherit the context).
_RATE_STATS: contextvars.ContextVar[dict[str, int] | None] = contextvars.ContextVar(
    "lm_rate_stats", default=None
)


def start_rate_limit_stats() -> dict[str, int]:
    """Count 429s and fallback-model calls for everything run in the current context."""
    stats = {"rate_limited_429": 0, "fallback_model_calls": 0, "fallback_model_ok": 0}
    _RATE_STATS.set(stats)
    return stats


def _bump(key: str) -> None:
    stats = _RATE_STATS.get()
    if stats is not None:
        stats[key] = stats.get(key, 0) + 1


def is_rate_limit(exc: BaseException) -> bool:
    """A 429 / RESOURCE_EXHAUSTED from Vertex (google-genai ClientError carries `code`)."""
    if getattr(exc, "code", None) == 429 or getattr(exc, "status_code", None) == 429:
        return True
    text = str(exc)
    return "RESOURCE_EXHAUSTED" in text or text.startswith("429")


MIN_ATTEMPT_S = 1.0  # a 429 retry is made only if at least this much of the deadline remains


async def _sleep(seconds: float) -> None:
    """Backoff sleep, looked up at call time so tests can patch it (or asyncio.sleep)."""
    await asyncio.sleep(seconds)


def _jitter(base: float) -> float:
    return base * random.uniform(0.8, 1.2)


@dataclass
class _Usage:
    prompt_tokens: int | None = None
    thought_tokens: int | None = None
    output_tokens: int | None = None


def live_thinking_budget() -> int | None:
    """The thinking budget for Check and Flow (AMI-26); None means the model's default.

    The AMI-24 bench measured text Check at 2.6 s p50 with default thinking and 1.38 s with a
    budget of 0, with the same decisions. Grading and the final analysis keep the default.
    """
    b = get_settings().LIVE_THINKING_BUDGET
    return None if b < 0 else b


def check_model_choice() -> None:
    """Warn about models the latency report excluded from the live path (AMI-24/26)."""
    model = get_settings().LM_MODEL
    if "3.7-flash" in model:
        log.warning(
            "LM_MODEL=%s: excluded from the live path by docs/latency-report.md (p90 46-59 s, "
            "rejects minimal thinking); use gemini-3.6-flash or gemini-3.5-flash",
            model,
        )


Part = str | AudioPart

_client: genai.Client | None = None
_other_clients: dict[str, genai.Client] = {}  # e.g. the fallback model's location


async def _get_client(location: str | None = None) -> genai.Client:
    """The shared Flash client; credentials are resolved off the event loop, once."""
    global _client
    s = get_settings()
    if location and location != s.lm_location:
        if location not in _other_clients:
            creds = await credentials_async()
            _other_clients.setdefault(
                location,
                genai.Client(
                    vertexai=True,
                    project=s.GOOGLE_CLOUD_PROJECT,
                    location=location,
                    credentials=creds,
                ),
            )
        return _other_clients[location]
    if _client is None:
        creds = await credentials_async()
        if _client is None:
            _client = genai.Client(
                vertexai=True,
                project=s.GOOGLE_CLOUD_PROJECT,
                location=s.lm_location,
                credentials=creds,
            )
    return _client


async def _warm_once() -> None:
    """One tiny text-only call: pays the credential fetch and the first-request cost."""
    client = await _get_client()
    await client.aio.models.generate_content(
        model=get_settings().LM_MODEL,
        contents="Reply OK.",
        config=types.GenerateContentConfig(temperature=0, max_output_tokens=5),
    )


async def warm_up(*, timeout_s: float = 40) -> bool:
    """Pay the ~25 s cold start before the interview instead of on the first Check/Flow.

    No-op under LM_FAKE or LM_WARM_UP=0. Failures are logged and ignored: the interview must
    never depend on it. Returns True when the warm-up call succeeded.
    """
    s = get_settings()
    check_model_choice()
    if s.LM_FAKE or not s.LM_WARM_UP:
        log.info("warm-up skipped (%s)", "LM_FAKE" if s.LM_FAKE else "LM_WARM_UP=0")
        return False
    t0 = time.perf_counter()
    try:
        async with asyncio.timeout(timeout_s):
            auth_ms = await warm_credentials()
            await _warm_once()
    except Exception as exc:  # noqa: BLE001
        log.warning(
            "warm-up failed (ignored) %dms %s: %s",
            (time.perf_counter() - t0) * 1000,
            type(exc).__name__,
            exc,
        )
        return False
    log.info(
        "warm-up ok %dms (credentials %s)",
        (time.perf_counter() - t0) * 1000,
        f"{auth_ms:.0f}ms" if auth_ms is not None else "sdk-managed",
    )
    return True


def _to_parts(parts: list[Part]) -> list[types.Part]:
    out: list[types.Part] = []
    for p in parts:
        if isinstance(p, AudioPart):
            out.append(types.Part.from_bytes(data=p.to_wav(), mime_type="audio/wav"))
        else:
            out.append(types.Part.from_text(text=p))
    return out


async def _once[T: BaseModel](
    system: str,
    parts: list[Part],
    schema: type[T],
    temperature: float,
    thinking_budget: int | None = None,
    *,
    model: str | None = None,
    location: str | None = None,
) -> tuple[T, _Usage]:
    s = get_settings()
    if s.LM_FAKE:
        from tests.fakes.lm import fake_call  # test-only dependency, never imported in prod

        out = await fake_call(system, parts, schema, temperature, thinking_budget=thinking_budget)
        return cast(T, out), _Usage()
    config = types.GenerateContentConfig(
        system_instruction=system,
        temperature=temperature,
        response_mime_type="application/json",
        response_schema=schema,
        thinking_config=(
            types.ThinkingConfig(thinking_budget=thinking_budget)
            if thinking_budget is not None
            else None
        ),
    )
    client = await (_get_client(location) if location else _get_client())
    resp: Any = await client.aio.models.generate_content(
        model=model or s.LM_MODEL,
        contents=[types.Content(role="user", parts=_to_parts(parts))],
        config=config,
    )
    text = resp.text
    if not text:
        raise LMError("empty response")
    um = getattr(resp, "usage_metadata", None)
    usage = _Usage(
        prompt_tokens=getattr(um, "prompt_token_count", None),
        thought_tokens=getattr(um, "thoughts_token_count", None),
        output_tokens=getattr(um, "candidates_token_count", None),
    )
    return schema.model_validate_json(text), usage


async def call_timed[T: BaseModel](
    system: str,
    parts: list[Part],
    schema: type[T],
    temperature: float,
    *,
    timeout_s: float | None = None,
    retries: int = 2,
    thinking_budget: int | None = None,
) -> tuple[T, LMTiming]:
    """One timed, retried, schema-validated call.

    `thinking_budget` (AMI-26) caps the model's thinking tokens; None keeps the model default.
    Time to first byte is not logged: non-streaming calls return everything at once, and the
    AMI-24 bench measured streaming first byte at about the total anyway (thinking comes first).
    """
    s = get_settings()
    timeout = timeout_s or s.LM_TIMEOUT_S
    if s.LM_FAKE:
        retries = 0  # the fake simulates the whole call, retries included
    audio_s = sum(p.seconds for p in parts if isinstance(p, AudioPart))
    name = schema.__name__
    primary = "fake" if s.LM_FAKE else s.LM_MODEL
    # Off unless set explicitly; switching models must not be used to get around quota.
    fallback = s.LM_FALLBACK_MODEL if not s.LM_FAKE else ""
    max_429 = 0 if s.LM_FAKE else s.LM_RATE_LIMIT_MAX_RETRIES
    t0 = time.perf_counter()
    deadline = t0 + timeout  # 429 retries share the call's deadline
    last: Exception | None = None
    attempt = 0
    rate_limited = 0
    on_fallback = False
    while True:
        attempt += 1
        model = fallback if on_fallback else primary
        log.info(
            "%s attempt=%d start model=%s parts=%d audio=%.1fs temp=%.1f thinking=%s timeout=%.0fs",
            name,
            attempt,
            model,
            len(parts),
            audio_s,
            temperature,
            "default" if thinking_budget is None else thinking_budget,
            timeout,
        )
        if attempt == 1:
            log.debug("%s system=%r", name, system)
            for p in parts:
                if isinstance(p, str):
                    log.debug("%s text=%r", name, p)
        a0 = time.perf_counter()
        attempt_timeout = timeout if rate_limited == 0 else max(MIN_ATTEMPT_S, deadline - a0)
        try:
            out, usage = await asyncio.wait_for(
                _once(
                    system,
                    parts,
                    schema,
                    temperature,
                    thinking_budget,
                    model=None if s.LM_FAKE else model,
                    location=s.LM_FALLBACK_LOCATION if on_fallback else None,
                ),
                timeout=attempt_timeout,
            )
            ms = int((time.perf_counter() - a0) * 1000)
            # The SDK omits thoughts_token_count when the model did not think; when usage is
            # reported at all, that means 0.
            thought = (usage.thought_tokens or 0) if usage.prompt_tokens is not None else None
            log.info(
                "%s attempt=%d ok %dms model=%s tokens prompt=%s thought=%s out=%s",
                name,
                attempt,
                ms,
                model,
                _tok(usage.prompt_tokens),
                _tok(thought),
                _tok(usage.output_tokens),
            )
            if on_fallback:
                _bump("fallback_model_ok")
                log.warning(
                    "%s answered by the fallback model %s after %d rate limit(s) on %s",
                    name,
                    model,
                    rate_limited,
                    primary,
                )
            log.debug("%s raw=%s", name, out.model_dump_json())
            return out, LMTiming(
                int((time.perf_counter() - t0) * 1000),
                attempt,
                audio_s,
                prompt_tokens=usage.prompt_tokens,
                thought_tokens=thought,
                output_tokens=usage.output_tokens,
                model=model,
                rate_limited=rate_limited,
            )
        except Exception as e:  # noqa: BLE001  timeout, API error, validation error
            last = e
            limited = is_rate_limit(e)
            log.warning(
                "%s attempt=%d fail %dms model=%s %s%s: %s",
                name,
                attempt,
                int((time.perf_counter() - a0) * 1000),
                model,
                type(e).__name__,
                " (rate limited)" if limited else "",
                e,
            )
            if limited:
                rate_limited += 1
                _bump("rate_limited_429")
                if on_fallback:
                    break  # the explicitly enabled fallback model was tried once
                if fallback and fallback != primary and rate_limited >= 2:
                    # Only when LM_FALLBACK_MODEL is set explicitly (off by default): a second
                    # 429 sends the same call once to that model.
                    _bump("fallback_model_calls")
                    on_fallback = True
                    await _sleep(_jitter(s.LM_RATE_LIMIT_BACKOFF_S))
                    continue
                # Same model, exponential backoff with jitter, within the call's deadline.
                wait = _jitter(
                    min(
                        s.LM_RATE_LIMIT_BACKOFF_MAX_S,
                        s.LM_RATE_LIMIT_BACKOFF_S * 2 ** (rate_limited - 1),
                    )
                )
                left = deadline - time.perf_counter()
                if rate_limited <= max_429 and left - wait >= MIN_ATTEMPT_S:
                    log.info(
                        "%s rate limited (%d/%d): retrying %s in %.2fs (%.1fs of deadline left)",
                        name,
                        rate_limited,
                        max_429,
                        model,
                        wait,
                        left,
                    )
                    await _sleep(wait)
                    continue
                log.warning(
                    "%s rate limited %d time(s): giving up on %s (%.1fs left of %.0fs deadline)",
                    name,
                    rate_limited,
                    model,
                    max(0.0, left),
                    timeout,
                )
                break
            if on_fallback or attempt > retries:
                break
            await _sleep(0.5 * attempt)
    raise LMError(f"{name} failed after {attempt} attempts: {last!r}")


async def call[T: BaseModel](
    system: str,
    parts: list[Part],
    schema: type[T],
    temperature: float,
    *,
    timeout_s: float | None = None,
    retries: int = 2,
    thinking_budget: int | None = None,
) -> T:
    out, _ = await call_timed(
        system,
        parts,
        schema,
        temperature,
        timeout_s=timeout_s,
        retries=retries,
        thinking_budget=thinking_budget,
    )
    return out


def _tok(n: int | None) -> str:
    return "-" if n is None else str(n)
