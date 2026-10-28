"""Thought process 2: word the next question from everything said so far.

AMI-25: text-only by default (`FLOW_INPUT=text`): Flow needs context and the next question, not
the answer audio. It can also run speculatively, before the answer exists, with the latest answer
marked "not yet available". Audio is used only when `FLOW_INPUT=audio` or no transcript exists.
"""

from __future__ import annotations

import re

from app.config import get_settings
from app.lm import client
from app.lm.check import select_input
from app.lm.client import AudioPart, LMTiming, live_thinking_budget
from app.lm.prompts import flow as prompt
from app.models import FlowOutput

TEMPERATURE = 0.2
ACK_MAX_WORDS = 4  # document, Flow prompt: "Acknowledge the previous answer in at most four
# neutral words, such as 'Thanks.' or 'Okay.'"

# Acknowledgement openers and the short neutral form each one is cut back to.
_ACK_FORMS: tuple[tuple[str, str], ...] = (
    ("thank you", "Thank you."),
    ("thanks", "Thanks."),
    ("okay", "Okay."),
    ("ok", "Okay."),
    ("got it", "Got it."),
    ("understood", "Understood."),
    ("i see", "I see."),
    ("all right", "Alright."),
    ("alright", "Alright."),
    ("right", "Right."),
    ("sure", "Sure."),
)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def _ack_form(text: str) -> str | None:
    """The short neutral form if `text` opens with an acknowledgement, else None."""
    low = re.sub(r"[^a-z ]+", " ", text.lower()).split()
    joined = " ".join(low)
    for opener, form in _ACK_FORMS:
        if joined == opener or joined.startswith(opener + " "):
            return form
    return None


def enforce_ack_limit(say: str, *, max_words: int = ACK_MAX_WORDS) -> tuple[str, str | None]:
    """Keep Flow's acknowledgement within ACK_MAX_WORDS (AMI-29).

    Returns (line, note). When the first sentence is an acknowledgement longer than the limit
    ("Thanks for sharing that background.") it is cut back to its neutral form ("Thanks.") and
    note is "trimmed". When the acknowledgement is fused into the question's own sentence,
    trimming would change the question, so the line is kept and note is "fused". A connecting
    sentence that is not an acknowledgement ("You mentioned the cloud migration.") is allowed by
    the document ("you may briefly connect it to something the candidate said") and kept.
    """
    line = say.strip()
    sentences = _SENTENCE_END.split(line)
    first = sentences[0]
    if len(sentences) < 2:
        clause = re.split(r"[,;:\u2014\u2013]| - ", first, maxsplit=1)[0]
        if len(clause.split()) > max_words and _ack_form(clause) and "?" in first:
            return line, "fused"
        return line, None
    if "?" in first or len(first.split()) <= max_words:
        return line, None
    form = _ack_form(first)
    if form is None:
        return line, None  # a connecting sentence, not an acknowledgement
    return f"{form} {' '.join(sentences[1:])}", "trimmed"


def name_first(say: str, name: str | None) -> tuple[str, bool]:
    """flow-v4.1: the name only at the very start of a sentence, never after an acknowledgement.
    "Got it. Hussain, while ..." becomes "Hussain, while ..." (the acknowledgement is optional).
    Returns (line, changed)."""
    if not name:
        return say, False
    sentences = _SENTENCE_END.split(say.strip(), maxsplit=1)
    if len(sentences) < 2:
        return say, False
    first, rest = sentences
    if "?" in first or len(first.split()) > 3 or _ack_form(first) is None:
        return say, False
    if not re.match(rf"{re.escape(name)}\b", rest, re.IGNORECASE):
        return say, False
    return rest, True


async def run_flow_input(
    bank_title: str,
    asked_so_far: list[str],
    earlier_transcripts: list[tuple[int, str]],
    current_asked_text: str,
    answer_pcm: bytes,
    next_question_text: str,
    transcript: str | None = None,
    *,
    input_mode: str | None = None,
    speculative: bool = False,
    name: str | None = None,
    profile_lines: list[str] | None = None,
    note_lines: list[str] | None = None,
    latest_answer: str | None = None,
    persona: str | None = None,
    next_question_tags: list[str] | None = None,
) -> tuple[FlowOutput, LMTiming, str]:
    """Returns (output, timing, input_used): "text", "audio" or "speculative".

    flow-v4 / flow-v4.1 (FLOW_PROMPT=v4 / v4.1) take the candidate context: `name` (only when
    the Brain allows it for this line), `profile_lines`, `note_lines` (one per earlier question) and
    `latest_answer`, the current question's whole answer so far (follow-up answers included).
    """
    s = get_settings()
    version = s.FLOW_PROMPT.lower()
    used = (
        "speculative"
        if speculative
        else select_input(transcript, answer_pcm, input_mode, s.FLOW_INPUT)
    )
    if version in prompt.CONTEXT_VERSIONS and used in ("speculative", "text"):
        latest = None if speculative else (latest_answer or transcript)
        text = prompt.user_text_v4(
            bank_title,
            name,
            profile_lines or [],
            note_lines or [],
            asked_so_far,
            current_asked_text,
            latest,
            next_question_text,
            next_question_tags if version == "v5" else None,
        )
        out, t = await client.call_timed(
            prompt.system_text(version, persona),
            [text],
            FlowOutput,
            TEMPERATURE,
            thinking_budget=live_thinking_budget(),
        )
        return out, t, used
    if used in ("speculative", "text"):
        text = prompt.user_text(
            bank_title,
            asked_so_far,
            earlier_transcripts,
            current_asked_text,
            next_question_text,
            None if speculative else transcript,
            version=version,
        )
        out, t = await client.call_timed(
            prompt.system_text(version),
            [text],
            FlowOutput,
            TEMPERATURE,
            thinking_budget=live_thinking_budget(),
        )
        return out, t, used
    before, after = prompt.user(
        bank_title, asked_so_far, earlier_transcripts, current_asked_text, next_question_text
    )
    out, t = await client.call_timed(
        prompt.SYSTEM,
        [before, AudioPart(answer_pcm), after],
        FlowOutput,
        TEMPERATURE,
        thinking_budget=live_thinking_budget(),
    )
    return out, t, "audio"


async def run_flow_timed(
    bank_title: str,
    asked_so_far: list[str],
    earlier_transcripts: list[tuple[int, str]],
    current_asked_text: str,
    answer_pcm: bytes,
    next_question_text: str,
    transcript: str | None = None,
    *,
    input_mode: str | None = None,
) -> tuple[FlowOutput, LMTiming]:
    out, t, _ = await run_flow_input(
        bank_title,
        asked_so_far,
        earlier_transcripts,
        current_asked_text,
        answer_pcm,
        next_question_text,
        transcript,
        input_mode=input_mode,
    )
    return out, t


async def run_flow(
    bank_title: str,
    asked_so_far: list[str],
    earlier_transcripts: list[tuple[int, str]],
    current_asked_text: str,
    answer_pcm: bytes,
    next_question_text: str,
    transcript: str | None = None,
) -> FlowOutput:
    out, _ = await run_flow_timed(
        bank_title,
        asked_so_far,
        earlier_transcripts,
        current_asked_text,
        answer_pcm,
        next_question_text,
        transcript,
    )
    return out
