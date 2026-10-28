"""A Brain stand-in that walks the bank in order. Ignores the answer entirely.

Speaks the same interface the InterviewLoop uses (`progress`, async `next_line`,
`record_asked_text`, `finish`, `abandon`), so `--stub` runs through the real loop.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.models import QuestionBank

NUDGE_LINE = "Take your time. Are you still there?"


@dataclass
class StubLine:
    say: str
    end: bool = False


class StubBrain:
    def __init__(self, bank: QuestionBank) -> None:
        self.bank = bank
        self.i = -1  # -1 = greeting not yet given
        self.asked: list[str] = []
        self.on_question_graded: Any = None

    @property
    def position(self) -> int:
        return max(1, min(self.i + 1, len(self.bank.questions)))

    @property
    def total(self) -> int:
        return len(self.bank.questions)

    @property
    def progress(self) -> tuple[int, int]:
        return (0 if self.i < 0 else self.position, self.total)

    async def next_line(
        self, answer_pcm: bytes = b"", *, nudge: bool = False, **_: Any
    ) -> StubLine:
        if nudge:
            return StubLine(NUDGE_LINE)
        qs = self.bank.questions
        self.i += 1
        if self.i == 0:
            return StubLine(f"{self.bank.greeting} {qs[0].text}")
        if self.i < len(qs):
            return StubLine(f"Thanks. {qs[self.i].text}")
        return StubLine(self.bank.closing, end=True)

    def record_asked_text(self, text: str) -> None:
        self.asked.append(text)

    async def finish(self, interview_id: str) -> dict[str, Any]:
        return {"interview_id": interview_id, "stub": True, "asked": self.asked}

    async def abandon(self, status: str) -> None:
        return None
