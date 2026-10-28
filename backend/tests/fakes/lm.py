"""Programmable fake for lm.client: tests push outputs (or exceptions), call() pops them."""

from __future__ import annotations

import asyncio
from collections import deque
from typing import Any

from pydantic import BaseModel

from app.models import (
    AnalysisOutput,
    AnalysisV4Output,
    AnalysisV5Output,
    CheckOutput,
    CriterionNote,
    CriterionScore,
    FlowOutput,
    GradeOutput,
    ImprovementV4,
    IntroCheckOutput,
    IntroProfile,
    OpeningOutput,
    QuestionNote,
)

# Queue of responses per schema name; tests push, call() pops. Empty queue -> default.
queues: dict[str, deque[Any]] = {}
calls: list[dict[str, Any]] = []  # every call recorded for assertions
# Seconds a call takes, per schema name (BUGS.md #15: a slow analysis); the client's timeout
# applies to the fake as to the real model.
delays: dict[str, float] = {}


# AMI-43: the fake analyze-v4 output (a stand-in for a real analysis; the quote of the first
# improvement only survives when a transcript contains it).
ANALYSIS_V4_FIXTURE = AnalysisV4Output(
    summary="fake summary",
    strengths=["Named a real situation."],
    improvements=[
        ImprovementV4(
            text="Finish every answer with a measurable result",
            how_to_fix="Close with one number.",
            question_ids=["1"],
            why="The impact stays unclear without a result.",
            quote="fake transcript",
            steps=[
                "Close with one number.",
                "Give a range if unsure.",
                "Say what you would change.",
            ],
            stronger_version="We moved [number of customers] onto one platform with no outage.",
            status="repeated",
        )
    ],
    say_more=["The outcome in numbers."],
    avoid_saying=["It was not bad."],
    spoken_feedback="Fake spoken feedback. Your full report is on screen now.",
    interview_summary="The candidate described a migration.",
    criterion_notes=[CriterionNote(criterion_id="depth", note="Fake criterion note.")],
    question_notes=[QuestionNote(question_id="1", note="Fake question note.")],
)


def push(obj: BaseModel | Exception, schema: type[BaseModel] | None = None) -> None:
    """Queue an output for its schema, or an exception: for `schema` if given, else for any call."""
    if isinstance(obj, Exception):
        key = schema.__name__ if schema is not None else "error"
    else:
        key = type(obj).__name__
    queues.setdefault(key, deque()).append(obj)


def reset() -> None:
    queues.clear()
    calls.clear()
    delays.clear()


def _default(schema: type[BaseModel]) -> BaseModel:
    if schema is CheckOutput:
        return CheckOutput(reason="fake", relevant=True, action="move_on", say="")
    if schema is FlowOutput:
        return FlowOutput(say="Okay. Next question: FAKE FLOW.")
    if schema is GradeOutput:
        return GradeOutput(
            transcript="fake transcript",
            criteria=[
                CriterionScore(id=c, score=3, evidence=[], reason="fake")
                for c in ("depth", "tradeoffs", "clarity")
            ],
        )
    if schema is AnalysisOutput:
        return AnalysisOutput(summary="fake summary")
    if schema is AnalysisV4Output:
        return ANALYSIS_V4_FIXTURE.model_copy(deep=True)
    if schema is AnalysisV5Output:
        return AnalysisV5Output.model_validate(ANALYSIS_V4_FIXTURE.model_dump())
    if schema is OpeningOutput:
        return OpeningOutput(
            introduction="Hi, thanks for joining. This is a fake introduction. Let's begin.",
            closing="Thanks. I'll put your feedback together now.",
        )
    if schema is IntroCheckOutput:
        return IntroCheckOutput(reason="fake", profile=IntroProfile(), action="done", say="")
    raise AssertionError(f"no fake for {schema}")


async def fake_call(
    system: str,
    parts: list[Any],
    schema: type[BaseModel],
    temperature: float,
    *,
    thinking_budget: int | None = None,
) -> BaseModel:
    calls.append(
        {
            "system": system,
            "parts": parts,
            "schema": schema.__name__,
            "temperature": temperature,
            "thinking_budget": thinking_budget,
        }
    )
    await asyncio.sleep(delays.get(schema.__name__, 0))
    q = queues.get(schema.__name__)
    if not q and schema in (AnalysisV4Output, AnalysisV5Output):
        # A test that queued an older shape: serve it in the schema asked for.
        for name in ("AnalysisV5Output", "AnalysisV4Output", "AnalysisOutput"):
            if name != schema.__name__ and queues.get(name):
                older = queues[name].popleft()
                if isinstance(older, Exception):
                    raise older
                data = older.model_dump(exclude={"criterion_notes", "question_notes"})
                if isinstance(older, AnalysisV4Output):
                    data = older.model_dump()
                for imp in data.get("improvements") or []:
                    imp.pop("id", None)
                    if schema is AnalysisV4Output:
                        imp.pop("continues", None)
                    elif imp.get("continues") is None:
                        imp["continues"] = ""
                progress = data.get("progress") or {}
                for a in progress.get("addressed_previous_improvements") or []:
                    if schema is AnalysisV4Output:
                        a.pop("id", None)
                return schema.model_validate(data)
    if q:
        head = q.popleft()
        if isinstance(head, Exception):
            raise head
        return head
    err = queues.get("error")
    if err:
        raise err.popleft()
    return _default(schema)
