"""Persistence hooks the InterviewLoop calls at the three write points (overview, "Data model")."""

from __future__ import annotations

from typing import Any, Protocol

from app.log import get_logger
from app.models import QuestionResult, Report


class Hooks(Protocol):
    async def on_status(self, interview_id: str, status: str, *, ended: bool = False) -> None: ...
    async def on_question_graded(self, interview_id: str, result: QuestionResult) -> None: ...
    async def on_report(self, report: Report) -> None: ...


class NullHooks:
    async def on_status(self, interview_id: str, status: str, *, ended: bool = False) -> None: ...
    async def on_question_graded(self, interview_id: str, result: QuestionResult) -> None: ...
    async def on_report(self, report: Report) -> None: ...


class LogHooks:
    """No persistence: logs what DbHooks (AMI-16) will write. Dev room and mic client use it."""

    def __init__(self) -> None:
        self.log = get_logger("db")

    async def on_status(self, interview_id: str, status: str, *, ended: bool = False) -> None:
        self.log.info(
            "interview=%s status=%s ended=%s (not persisted)", interview_id, status, ended
        )

    async def on_question_graded(self, interview_id: str, result: QuestionResult) -> None:
        self.log.info(
            "interview=%s question=%s position=%d status=%s score=%s (not persisted)",
            interview_id,
            result.question_id,
            result.position,
            result.status,
            result.score,
        )

    async def on_report(self, report: Report) -> None:
        self.log.info(
            "interview=%s report overall=%s criteria=%s (not persisted)",
            report.interview_id,
            report.overall_score,
            report.criteria,
        )


class DbHooks:
    """Persistence (AMI-16): status changes, each graded question, and the report row.

    The interview row itself is inserted by `POST /api/interviews` (write point 1) before the
    WebSocket connects.
    """

    def __init__(self, db: Any) -> None:  # Any: app.db.Db (imported lazily to keep this light)
        self.db = db

    async def on_status(self, interview_id: str, status: str, *, ended: bool = False) -> None:
        await self.db.set_status(interview_id, status, ended=ended)

    async def on_question_graded(self, interview_id: str, result: QuestionResult) -> None:
        await self.db.upsert_question(interview_id, result)

    async def on_report(self, report: Report) -> None:
        await self.db.insert_report(report)
