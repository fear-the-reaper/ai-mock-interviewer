"""Per-question grading (one background call) plus delivery metrics computed in code."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.config import get_settings
from app.lm import client
from app.lm.client import AudioPart, LMTiming
from app.lm.prompts import grade as prompt
from app.models import CriterionScore, DeliveryMetrics, GradeOutput, Question, Rubric

TEMPERATURE = 0.0
FILLERS = {
    "um",
    "uh",
    "er",
    "ah",
    "like",
    "you know",
    "basically",
    "actually",
    "sort of",
    "kind of",
}


@dataclass
class TranscriptChunk:
    text: str
    at: float  # seconds since the question's turn started (monotonic-based)


@dataclass
class AnswerTiming:
    """What the Call/Brain recorded for one question, used for delivery metrics."""

    question_asked_at: float  # when Live finished saying the question (playback_done)
    chunks: list[TranscriptChunk] = field(default_factory=list)
    answer_seconds: float = 0.0  # total duration of kept audio (len(pcm) / 32000)
    followups_needed: int = 0


def count_fillers(transcript: str) -> int:
    t = " " + re.sub(r"[^a-z' ]+", " ", transcript.lower()) + " "
    return sum(t.count(f" {f} ") for f in FILLERS)


def metrics(transcript: str, timing: AnswerTiming) -> DeliveryMetrics:
    words = len(transcript.split())
    secs = timing.answer_seconds
    wpm = (words / secs * 60.0) if secs > 0 else 0.0
    first = next((c.at for c in timing.chunks if c.text.strip()), None)
    ttfw = (first - timing.question_asked_at) if first is not None else None
    fillers = (count_fillers(transcript) / words * 100.0) if words else 0.0
    return DeliveryMetrics(
        answer_seconds=round(secs, 2),
        words=words,
        words_per_minute=round(wpm, 1),
        time_to_first_word_s=None if ttfw is None else round(max(ttfw, 0.0), 2),
        fillers_per_100_words=round(fillers, 1),
        followups_needed=timing.followups_needed,
    )


async def run_grade_timed(
    question: Question, asked_text: str, followups: list[str], rubric: Rubric, clips: list[bytes]
) -> tuple[GradeOutput, LMTiming]:
    text = prompt.user(
        asked_text,
        followups,
        question.key_points,
        [(c.id, c.name, c.description) for c in rubric.criteria],
        question.tags,  # AMI-38: "Question categories" (no line for an untagged question)
    )
    parts: list[client.Part] = [text, *[AudioPart(c) for c in clips]]
    out, t = await client.call_timed(
        prompt.SYSTEM, parts, GradeOutput, TEMPERATURE, timeout_s=get_settings().GRADE_TIMEOUT_S
    )
    return _align(out, rubric), t


async def run_grade(
    question: Question, asked_text: str, followups: list[str], rubric: Rubric, clips: list[bytes]
) -> GradeOutput:
    out, _ = await run_grade_timed(question, asked_text, followups, rubric, clips)
    return out


def _align(out: GradeOutput, rubric: Rubric) -> GradeOutput:
    """Guarantee one CriterionScore per rubric criterion, in rubric order; missing ones score 1."""
    by_id = {c.id: c for c in out.criteria}
    out.criteria = [
        by_id.get(c.id) or CriterionScore(id=c.id, score=1, reason="missing from grader")
        for c in rubric.criteria
    ]
    return out
