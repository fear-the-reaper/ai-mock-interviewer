"""Thought process 1: is the answer relevant, and what happens next?

AMI-25: runs on Live's input transcript when `CHECK_INPUT=text` and the transcript is plausible
for the buffered audio; otherwise on the audio (the document's original input).
"""

from __future__ import annotations

from app.config import get_settings
from app.lm import client
from app.lm.client import AudioPart, LMTiming, live_thinking_budget
from app.lm.prompts import check as prompt
from app.lm.prompts.persona import categories_line
from app.models import CheckOutput, Question

TEMPERATURE = 0.2
PCM_BYTES_PER_SECOND = 16000 * 2


def transcript_plausible(transcript: str | None, audio_s: float, min_words_per_10s: float) -> bool:
    """A transcript is trusted when it has words and is not implausibly short for the audio."""
    words = len(transcript.split()) if transcript else 0
    if words == 0:
        return False
    if audio_s < 3:
        return True
    return words >= min_words_per_10s * audio_s / 10


def select_input(transcript: str | None, answer_pcm: bytes, mode: str | None, setting: str) -> str:
    """Returns "text" or "audio"."""
    mode = (mode or setting).lower()
    s = get_settings()
    audio_s = len(answer_pcm) / PCM_BYTES_PER_SECOND
    if mode == "text" and transcript_plausible(transcript, audio_s, s.TRANSCRIPT_MIN_WORDS_PER_10S):
        return "text"
    if answer_pcm:
        return "audio"
    return "text" if transcript else "audio"


async def run_check_input(
    question: Question,
    asked_text: str,
    followups_asked: list[str],
    answer_pcm: bytes,
    transcript: str | None = None,
    *,
    input_mode: str | None = None,
    profile_lines: list[str] | None = None,
    note_lines: list[str] | None = None,
    persona: str | None = None,
) -> tuple[CheckOutput, LMTiming, str]:
    """`followups_asked` holds only follow-ups (not clarifications); the Brain tracks that.

    check-v3 (CHECK_PROMPT=v3, docs/interview-stages.md §4.3) prepends what the candidate has
    told the interviewer so far (`profile_lines`, `note_lines`) and returns a `note`.
    check-v4 (CHECK_PROMPT=v4, AMI-38) puts that under the interviewer persona and adds the
    question's categories (its tags).
    Returns (output, timing, input_used) where input_used is "text" or "audio".
    """
    followups_left = 0 if followups_asked else 1
    s = get_settings()
    version = s.CHECK_PROMPT.lower()
    v4 = version == "v4"
    v3 = version == "v3" or v4
    context = prompt.context_v3(profile_lines or [], note_lines or []) if v3 else ""
    if v4:
        context += categories_line(question.tags)
    used = select_input(transcript, answer_pcm, input_mode, s.CHECK_INPUT)
    if used == "text":
        text = context + prompt.user_text(
            asked_text, question.key_points, followups_asked, followups_left, transcript or ""
        )
        system = (
            prompt.system_v4(persona, text=True)
            if v4
            else prompt.SYSTEM_TEXT_V3
            if v3
            else prompt.SYSTEM_TEXT
        )
        out, t = await client.call_timed(
            system,
            [text],
            CheckOutput,
            TEMPERATURE,
            thinking_budget=live_thinking_budget(),
        )
        return out, t, "text"
    text = context + prompt.user(asked_text, question.key_points, followups_asked, followups_left)
    out, t = await client.call_timed(
        prompt.system_v4(persona, text=False) if v4 else prompt.SYSTEM_V3 if v3 else prompt.SYSTEM,
        [text, AudioPart(answer_pcm)],
        CheckOutput,
        TEMPERATURE,
        thinking_budget=live_thinking_budget(),
    )
    return out, t, "audio"


async def run_check_timed(
    question: Question,
    asked_text: str,
    followups_asked: list[str],
    answer_pcm: bytes,
    transcript: str | None = None,
    *,
    input_mode: str | None = None,
) -> tuple[CheckOutput, LMTiming]:
    out, t, _ = await run_check_input(
        question, asked_text, followups_asked, answer_pcm, transcript, input_mode=input_mode
    )
    return out, t


async def run_check(
    question: Question,
    asked_text: str,
    followups_asked: list[str],
    answer_pcm: bytes,
    transcript: str | None = None,
) -> CheckOutput:
    out, _ = await run_check_timed(question, asked_text, followups_asked, answer_pcm, transcript)
    return out
