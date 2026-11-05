"""AMI-37 data model v3 (docs/wave10-product.md §2): questions, interview templates and the
session snapshot the Brain runs from.

A *question* is reusable (text, private key points, tags). An *interview* is a template: title,
interviewer persona, an ordered list of 1-15 questions, one rubric, tags. A *session* is one
attempt; at creation it stores a snapshot of the interview (title, persona, tags, the questions
with their key points, in order), so later edits to the template never change a past session.

There is no intro stage for sessions built from this model (owner, 2026-10-24): the session opens
with an introduction to the interview, then question 1; the closing leads into the spoken
feedback. AMI-38 writes both in the persona's voice at session creation; these defaults are the
fallback.
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, Field, field_validator

from app.models import Question, QuestionBank

MAX_QUESTIONS = 15
MAX_KEY_POINTS = 8
MAX_TAGS = 10
MAX_IMPORT = 100
# AMI-64: the interview-type tags (docs/content/interview-types.md), in display order. Residency
# starters carry them as ordinary tags; ask_questions.who holds only these.
INTERVIEW_TYPES = ("pd-interview", "resident-interview", "faculty-interview", "chair-interview")

DEFAULT_OPENING = (
    "Hi{name_clause}, thanks for joining. I'll be your interviewer today. I'll ask you "
    "{question_count} questions, and at the end I'll give you some quick feedback. Let's begin."
)
DEFAULT_CLOSING = (
    "That's all my questions{name_clause}. Give me a moment while I put your feedback together."
)


# Letters, digits, spaces and a few separators: no commas, quotes or braces, which would break
# the array filters the API sends (`tags=cs.{a,b}`).
_TAG = re.compile(r"^[\w][\w +#&/.-]*$")


def normalize_tags(tags: list[str]) -> list[str]:
    """Lowercase, trimmed, de-duplicated in order; each 1-30 characters, at most 10."""
    out: list[str] = []
    for raw in tags:
        t = " ".join(str(raw).split()).lower()
        if not t:
            continue
        if len(t) > 30:
            raise ValueError(f"tag {t[:30]!r}… is longer than 30 characters")
        if not _TAG.match(t):
            raise ValueError(f"tag {t!r}: use letters, digits, spaces and - _ . / & + #")
        if t not in out:
            out.append(t)
    if len(out) > MAX_TAGS:
        raise ValueError(f"at most {MAX_TAGS} tags")
    return out


def _key_points(points: list[str]) -> list[str]:
    out = [" ".join(str(p).split()) for p in points]
    out = [p for p in out if p]
    if len(out) > MAX_KEY_POINTS:
        raise ValueError(f"at most {MAX_KEY_POINTS} key points")
    for p in out:
        if len(p) > 200:
            raise ValueError("a key point is longer than 200 characters")
    return out


def _question_text(text: str) -> str:
    t = " ".join(str(text).split())
    if not 1 <= len(t) <= 500:
        raise ValueError("question must be 1-500 characters")
    return t


class QuestionIn(BaseModel):
    question: str
    key_points: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)

    @field_validator("question")
    @classmethod
    def _question(cls, v: str) -> str:
        return _question_text(v)

    @field_validator("key_points")
    @classmethod
    def _points(cls, v: list[str]) -> list[str]:
        return _key_points(v)

    @field_validator("tags")
    @classmethod
    def _tags(cls, v: list[str]) -> list[str]:
        return normalize_tags(v)


class QuestionPatch(BaseModel):
    question: str | None = None
    key_points: list[str] | None = None
    tags: list[str] | None = None

    @field_validator("question")
    @classmethod
    def _question(cls, v: str | None) -> str | None:
        return None if v is None else _question_text(v)

    @field_validator("key_points")
    @classmethod
    def _points(cls, v: list[str] | None) -> list[str] | None:
        return None if v is None else _key_points(v)

    @field_validator("tags")
    @classmethod
    def _tags(cls, v: list[str] | None) -> list[str] | None:
        return None if v is None else normalize_tags(v)


def _title(v: str) -> str:
    t = " ".join(str(v).split())
    if not 1 <= len(t) <= 120:
        raise ValueError("title must be 1-120 characters")
    return t


def _persona(v: str) -> str:
    t = str(v).strip()
    if len(t) > 600:
        raise ValueError("interviewer_persona must be at most 600 characters")
    return t


def _question_ids(v: list[int]) -> list[int]:
    if not 1 <= len(v) <= MAX_QUESTIONS:
        raise ValueError(f"an interview has 1-{MAX_QUESTIONS} questions")
    if len(set(v)) != len(v):
        raise ValueError("a question appears twice")
    return v


class InterviewIn(BaseModel):
    title: str
    interviewer_persona: str = ""
    question_ids: list[int]
    rubric_id: str
    tags: list[str] = Field(default_factory=list)

    @field_validator("title")
    @classmethod
    def _t(cls, v: str) -> str:
        return _title(v)

    @field_validator("interviewer_persona")
    @classmethod
    def _p(cls, v: str) -> str:
        return _persona(v)

    @field_validator("question_ids")
    @classmethod
    def _q(cls, v: list[int]) -> list[int]:
        return _question_ids(v)

    @field_validator("tags")
    @classmethod
    def _g(cls, v: list[str]) -> list[str]:
        return normalize_tags(v)


class InterviewPatch(BaseModel):
    title: str | None = None
    interviewer_persona: str | None = None
    question_ids: list[int] | None = None
    rubric_id: str | None = None
    tags: list[str] | None = None

    @field_validator("title")
    @classmethod
    def _t(cls, v: str | None) -> str | None:
        return None if v is None else _title(v)

    @field_validator("interviewer_persona")
    @classmethod
    def _p(cls, v: str | None) -> str | None:
        return None if v is None else _persona(v)

    @field_validator("question_ids")
    @classmethod
    def _q(cls, v: list[int] | None) -> list[int] | None:
        return None if v is None else _question_ids(v)

    @field_validator("tags")
    @classmethod
    def _g(cls, v: list[str] | None) -> list[str] | None:
        return None if v is None else normalize_tags(v)


def parse_import(payload: Any) -> list[QuestionIn]:
    """`POST /questions/import`: a list of questions, `{"questions": [...]}` in the new shape, or
    an old bank JSON (questions with `text`), whose title, greeting, intro and closing are not
    kept (they are no longer stored). Raises ValueError with a readable message."""
    items: Any = payload
    if isinstance(payload, dict):
        items = payload.get("questions")
    if not isinstance(items, list) or not items:
        raise ValueError("expected a non-empty list of questions or a bank JSON with questions")
    if len(items) > MAX_IMPORT:
        raise ValueError(f"at most {MAX_IMPORT} questions per import")
    out: list[QuestionIn] = []
    for i, item in enumerate(items, 1):
        if not isinstance(item, dict):
            raise ValueError(f"question {i}: not an object")
        text = item.get("question", item.get("text"))
        try:
            out.append(
                QuestionIn(
                    question=text if isinstance(text, str) else "",
                    key_points=list(item.get("key_points") or []),
                    tags=list(item.get("tags") or []),
                )
            )
        except ValueError as e:
            raise ValueError(f"question {i}: {e}") from e
    return out


class SnapshotQuestion(BaseModel):
    id: str = Field(min_length=1)  # the question's id as text (session_questions.question_id)
    question: str = Field(min_length=1)
    key_points: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)


class InterviewSnapshot(BaseModel):
    """What a session stores of its interview at creation (sessions.interview_snapshot)."""

    title: str
    interviewer_persona: str = ""
    tags: list[str] = Field(default_factory=list)
    questions: list[SnapshotQuestion] = Field(min_length=1, max_length=MAX_QUESTIONS)


def build_snapshot(interview: dict[str, Any], questions: list[dict[str, Any]]) -> dict[str, Any]:
    """The snapshot of a template row and its question rows (in interview order)."""
    snap = InterviewSnapshot(
        title=interview["title"],
        interviewer_persona=interview.get("interviewer_persona") or "",
        tags=list(interview.get("tags") or []),
        questions=[
            SnapshotQuestion(
                id=str(q["id"]),
                question=q["question"],
                key_points=list(q.get("key_points") or []),
                tags=list(q.get("tags") or []),
            )
            for q in questions
        ],
    )
    return snap.model_dump(mode="json")


def is_legacy_snapshot(data: dict[str, Any]) -> bool:
    """Sessions created before AMI-37 stored the bank JSON (questions with `text`)."""
    qs = data.get("questions") or []
    return bool(qs) and isinstance(qs[0], dict) and "text" in qs[0]


def bank_from_snapshot(
    data: dict[str, Any], *, opening: str | None = None, closing: str | None = None
) -> QuestionBank:
    """The QuestionBank the Brain runs: no intro block (the opening, then question 1), the
    persona-written closing or the default. A pre-AMI-37 snapshot is read as the bank it was."""
    if is_legacy_snapshot(data):
        return QuestionBank.model_validate(data)
    snap = InterviewSnapshot.model_validate(data)
    stored = (opening or "").strip()
    return QuestionBank(
        title=snap.title,
        # AMI-38: a stored opening (persona-written or the template, at session creation) already
        # ends with question 1; without one the Brain adds question 1 after the default.
        greeting=stored or DEFAULT_OPENING,
        greeting_has_question=bool(stored),
        persona=snap.interviewer_persona,
        closing=(closing or "").strip() or DEFAULT_CLOSING,
        questions=[
            Question(id=q.id, text=q.question, key_points=q.key_points, tags=q.tags)
            for q in snap.questions
        ],
    )
