Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md

# AMI-06: Brain state machine, decision table, scoring arithmetic (5 pts, blocked by: AMI-03, AMI-05)

**Agent:** backend-developer · **Wave:** 4 · **Risk:** Medium

## Summary

`app/brain.py` is the state machine the CLI (AMI-07) and the server (AMI-14) share. Every interviewer line, greeting included, comes from `Brain.next_line()`. It runs Check ∥ Flow on the buffered answer audio, applies the document's decision table and fallbacks, starts background grading when a question closes, and at the end awaits grading, computes all scores in code (`app/scoring.py`), and runs the final analysis. No model ever does arithmetic.

## Implementation Steps

1. **`backend/app/scoring.py`** — pure functions, floats everywhere, empty sets handled explicitly.
   ```python
   from app.models import CriterionScore, QuestionResult, Rubric


   def normalise_weights(rubric: Rubric) -> dict[str, float]:
       total = float(sum(c.weight for c in rubric.criteria))
       return {c.id: c.weight / total for c in rubric.criteria}


   def question_score(criteria: list[CriterionScore], weights: dict[str, float]) -> float | None:
       """Weighted mean of the criterion scores. None when nothing is scored."""
       scored = [(weights[c.id], c.score) for c in criteria if c.id in weights]
       if not scored:
           return None
       w_sum = sum(w for w, _ in scored)
       if w_sum == 0:
           return None
       return round(sum(w * s for w, s in scored) / w_sum, 2)


   def _counted(results: list[QuestionResult]) -> list[QuestionResult]:
       # graded and no_answer count (no_answer carries the lowest grade); ungraded is a system error and is excluded
       return [r for r in results if r.result is not None and r.status != "ungraded"]


   def criterion_averages(results: list[QuestionResult], rubric: Rubric) -> dict[str, float]:
       out: dict[str, float] = {}
       counted = _counted(results)
       for c in rubric.criteria:
           scores = [cs.score for r in counted for cs in r.result.criteria if cs.id == c.id]  # type: ignore[union-attr]
           if scores:
               out[c.id] = round(sum(scores) / len(scores), 2)
       return out


   def overall_score(criteria_avg: dict[str, float], weights: dict[str, float]) -> float | None:
       pairs = [(weights[cid], avg) for cid, avg in criteria_avg.items() if cid in weights]
       if not pairs:
           return None
       w_sum = sum(w for w, _ in pairs)
       return None if w_sum == 0 else round(sum(w * a for w, a in pairs) / w_sum, 2)
   ```

2. **`backend/app/brain.py`**
   ```python
   from __future__ import annotations

   import asyncio
   import logging
   from collections.abc import Awaitable, Callable
   from dataclasses import dataclass, field
   from enum import StrEnum

   from app import scoring
   from app.lm.analyze import run_analyze
   from app.lm.check import run_check
   from app.lm.client import LMError
   from app.lm.flow import run_flow
   from app.lm.grade import AnswerTiming, metrics as delivery_metrics, run_grade
   from app.lm.prompts import VERSIONS
   from app.models import (
       AnalysisOutput, CheckOutput, FlowOutput, GradeOutput, Question, QuestionBank, QuestionResult,
       Report, Rubric, lowest_grade,
   )

   log = logging.getLogger("brain")
   NUDGE_LINE = "Take your time. Are you still there?"
   MAX_CLARIFY = 2
   PCM_BYTES_PER_SECOND = 16000 * 2


   class State(StrEnum):
       GREETING = "GREETING"
       SESSION = "SESSION"
       ANALYZING = "ANALYZING"
       COMPLETE = "COMPLETE"
       CANCELLED = "CANCELLED"
       ABORTED = "ABORTED"
       FAILED = "FAILED"


   @dataclass
   class NextLine:
       say: str
       end: bool = False


   @dataclass
   class _QState:
       position: int                      # 1-based
       question: Question
       asked_text: str                    # planned text until record_asked_text() overwrites it
       followups: list[str] = field(default_factory=list)
       clarifies: int = 0
       kept_clips: list[bytes] = field(default_factory=list)
       timing: AnswerTiming = field(default_factory=lambda: AnswerTiming(question_asked_at=0.0))
       result: QuestionResult | None = None
       task: asyncio.Task | None = None


   class Brain:
       def __init__(self, bank: QuestionBank, rubric: Rubric) -> None:
           self.bank = bank
           self.rubric = rubric
           self.weights = scoring.normalise_weights(rubric)
           self.state = State.GREETING
           self.questions: list[_QState] = []
           self._pending: str | None = None   # "question" | "followup" | "clarify" | None
           self.on_question_graded: Callable[[QuestionResult], Awaitable[None]] | None = None

       # ---- public API --------------------------------------------------------------
       @property
       def current(self) -> _QState | None:
           return self.questions[-1] if self.questions and self.state == State.SESSION else None

       @property
       def progress(self) -> tuple[int, int]:
           return (len(self.questions), len(self.bank.questions))

       def record_asked_text(self, text: str) -> None:
           """Called with Live's output transcript after each spoken line, so the record shows what was heard."""
           q = self.questions[-1] if self.questions else None
           if q is None or not text.strip():
               return
           if self._pending == "question":
               q.asked_text = text.strip()
           elif self._pending == "followup" and q.followups:
               q.followups[-1] = text.strip()
           self._pending = None

       async def next_line(
           self,
           answer_pcm: bytes,
           *,
           nudge: bool = False,
           transcript_words: int | None = None,
           timing: AnswerTiming | None = None,
       ) -> NextLine:
           if nudge:
               return NextLine(NUDGE_LINE)
           if self.state == State.GREETING:
               return self._greeting()
           if self.state != State.SESSION:
               return NextLine("", end=True)
           if transcript_words == 0 or not answer_pcm:
               return NextLine("")          # cough or noise: stay silent, buffer keeps growing
           q = self.questions[-1]
           if timing is not None:
               q.timing = timing
           q.timing.answer_seconds += len(answer_pcm) / PCM_BYTES_PER_SECOND
           return await self._decide(q, answer_pcm)

       async def finish(self, interview_id: str) -> Report:
           """Await grading, compute scores in code, run the final analysis. Safe to call from any state."""
           if self.state in (State.GREETING, State.SESSION, State.ANALYZING):
               if self.state != State.ANALYZING:
                   self.state = State.ABORTED
           # close an open question with whatever it has
           if self.questions and self.questions[-1].result is None and self.questions[-1].task is None:
               self._close(self.questions[-1])
           await asyncio.gather(*[q.task for q in self.questions if q.task], return_exceptions=True)
           results = [q.result for q in self.questions if q.result is not None]
           criteria_avg = scoring.criterion_averages(results, self.rubric)
           overall = scoring.overall_score(criteria_avg, self.weights)
           try:
               analysis = await run_analyze(results, criteria_avg, overall)
           except LMError:
               log.error("final analysis failed")
               analysis = AnalysisOutput(summary="Written feedback is unavailable because of a system error.")
           if self.state == State.ANALYZING:
               self.state = State.COMPLETE
           return Report(
               interview_id=interview_id, overall_score=overall, criteria=criteria_avg,
               questions=results, analysis=analysis, prompt_version=VERSIONS["analyze"],
           )

       async def abandon(self, status: str) -> None:
           """Non-COMPLETE ending (CANCELLED | ABORTED | FAILED): save what was graded, run no analysis.
           Grading tasks already running get up to GRADE_TIMEOUT_S to land (each calls on_question_graded
           through _close's done-callback); the rest are cancelled. Used by the InterviewLoop (AMI-14)."""
           self.state = State(status)
           assert self.state in (State.CANCELLED, State.ABORTED, State.FAILED)
           running = [q.task for q in self.questions if q.task and not q.task.done()]
           if running:
               done, pending = await asyncio.wait(running, timeout=get_settings().GRADE_TIMEOUT_S)
               for t in pending:
                   t.cancel()

       # ---- internals ---------------------------------------------------------------
       def _greeting(self) -> NextLine:
           self.state = State.SESSION
           self._open(self.bank.questions[0])
           return NextLine(f"{self.bank.greeting} {self.bank.questions[0].text}")

       def _open(self, question: Question) -> None:
           self.questions.append(_QState(len(self.questions) + 1, question, question.text))
           self._pending = "question"

       def _next_question(self) -> Question | None:
           i = len(self.questions)
           return self.bank.questions[i] if i < len(self.bank.questions) else None

       async def _decide(self, q: _QState, answer_pcm: bytes) -> NextLine:
           nxt = self._next_question()
           check_t = asyncio.create_task(run_check(q.question, q.asked_text, q.followups, answer_pcm))
           flow_t = (
               asyncio.create_task(run_flow(
                   self.bank.title,
                   self._asked_so_far(),
                   self._earlier_transcripts(),
                   q.asked_text, answer_pcm, nxt.text,
               ))
               if nxt is not None else None
           )
           check_r, flow_r = await asyncio.gather(check_t, flow_t or asyncio.sleep(0), return_exceptions=True)

           if isinstance(check_r, CheckOutput):
               check = check_r
           else:
               log.error("check failed: %r", check_r)
               check = CheckOutput(reason="check failed", relevant=True, action="move_on", say="")
           flow: FlowOutput | None = flow_r if isinstance(flow_r, FlowOutput) else None
           if nxt is not None and flow is None:
               log.error("flow failed: %r", flow_r)

           if check.relevant:
               q.kept_clips.append(answer_pcm)

           action = check.action
           say = check.say.strip()
           # decision-table guards
           if action in ("follow_up", "clarify") and not say:
               action = "move_on"
           if action == "follow_up" and q.followups:
               action = "move_on"           # one follow-up per question
           if action == "clarify" and q.clarifies >= MAX_CLARIFY:
               action = "move_on"           # after two clarifications, clarify is move_on

           if action == "follow_up":
               q.followups.append(say)
               q.timing.followups_needed += 1
               self._pending = "followup"
               return NextLine(say)
           if action == "clarify":
               q.clarifies += 1
               self._pending = "clarify"
               return NextLine(say)

           # move_on: close, grade, advance
           self._close(q)
           if nxt is None:
               self.state = State.ANALYZING
               self._pending = None
               return NextLine(self.bank.closing, end=True)
           self._open(nxt)
           line = flow.say.strip() if flow and flow.say.strip() else nxt.text
           return NextLine(line)

       def _close(self, q: _QState) -> None:
           if q.result is not None or q.task is not None:
               return
           if not q.kept_clips:
               # "I don't know", skip, silence, off-topic: lowest score on every criterion, still counted
               grade = lowest_grade(self.rubric)
               q.result = self._make_result(q, grade, "no_answer")
               return
           q.task = asyncio.create_task(self._grade(q))

       async def _grade(self, q: _QState) -> None:
           try:
               grade = await run_grade(q.question, q.asked_text, q.followups, self.rubric, q.kept_clips)
               q.result = self._make_result(q, grade, "graded")
           except LMError:
               log.error("grading failed for %s; marking ungraded", q.question.id)
               q.result = self._make_result(q, None, "ungraded")
           finally:
               q.kept_clips.clear()       # audio is dropped after grading
           if self.on_question_graded:
               await self.on_question_graded(q.result)

       def _make_result(self, q: _QState, grade: GradeOutput | None, status: str) -> QuestionResult:
           return QuestionResult(
               position=q.position, question_id=q.question.id, asked_text=q.asked_text,
               followups=list(q.followups), result=grade,
               score=scoring.question_score(grade.criteria, self.weights) if grade else None,
               metrics=delivery_metrics(grade.transcript if grade else "", q.timing),
               status=status, prompt_version=VERSIONS["grade"],
           )

       def _asked_so_far(self) -> list[str]:
           out: list[str] = []
           for q in self.questions:
               out.append(q.asked_text)
               out.extend(q.followups)
           return out

       def _earlier_transcripts(self) -> list[tuple[int, str]]:
           return [(q.position, q.result.result.transcript) for q in self.questions
                   if q.result and q.result.result and q.result.status == "graded"]
   ```

3. **Note the fallbacks and record them in `DECISIONS.md`:**
   - Check failure after retries → treated as `move_on` with `relevant=True` (the answer is kept and graded; the candidate is not penalised for a system error).
   - Flow failure or empty Flow `say` → the bank's raw next question text.
   - `finish()` from SESSION (user ended / socket dropped) closes the open question with whatever clips it has.

## Files to Modify

| File | Action | Description |
|------|--------|-------------|
| `backend/app/scoring.py` | Modify | `normalise_weights`, `question_score`, `criterion_averages`, `overall_score` |
| `backend/app/brain.py` | Modify | `State`, `NextLine`, `Brain` |
| `backend/tests/test_scoring.py` | Create | Arithmetic tests |
| `backend/tests/test_brain.py` | Create | Decision-table and lifecycle tests |

## Tests

### File: `backend/tests/test_scoring.py`

```python
import pytest

from app import scoring
from app.models import AnalysisOutput, Criterion, CriterionScore, GradeOutput, QuestionResult, Rubric


@pytest.fixture
def rubric():
    return Rubric(title="r", criteria=[
        Criterion(id="depth", name="D", weight=2, description="x"),
        Criterion(id="tradeoffs", name="T", weight=1, description="x"),
        Criterion(id="clarity", name="C", weight=1, description="x"),
    ])


def grade(d, t, c):
    return GradeOutput(transcript="t", criteria=[
        CriterionScore(id="depth", score=d), CriterionScore(id="tradeoffs", score=t), CriterionScore(id="clarity", score=c),
    ])


def qr(pos, g, status="graded"):
    return QuestionResult(position=pos, question_id=f"q{pos}", asked_text="a", result=g, status=status)


def test_normalise_weights(rubric):
    assert scoring.normalise_weights(rubric) == {"depth": 0.5, "tradeoffs": 0.25, "clarity": 0.25}


def test_question_score_weighted_mean(rubric):
    w = scoring.normalise_weights(rubric)
    assert scoring.question_score(grade(5, 1, 1).criteria, w) == 3.0
    assert scoring.question_score(grade(1, 1, 1).criteria, w) == 1.0
    assert scoring.question_score(grade(4, 3, 2).criteria, w) == 3.25


def test_question_score_empty_is_none(rubric):
    assert scoring.question_score([], scoring.normalise_weights(rubric)) is None
    assert scoring.question_score([CriterionScore(id="unknown", score=5)], scoring.normalise_weights(rubric)) is None


def test_criterion_averages_use_floats_and_include_no_answer(rubric):
    results = [qr(1, grade(4, 4, 4)), qr(2, grade(1, 1, 1), "no_answer"), qr(3, grade(3, 2, 5))]
    avg = scoring.criterion_averages(results, rubric)
    assert avg == {"depth": 2.67, "tradeoffs": 2.33, "clarity": 3.33}


def test_ungraded_excluded_from_averages(rubric):
    results = [qr(1, grade(4, 4, 4)), qr(2, None, "ungraded")]
    assert scoring.criterion_averages(results, rubric) == {"depth": 4.0, "tradeoffs": 4.0, "clarity": 4.0}


def test_empty_results_give_no_scores(rubric):
    w = scoring.normalise_weights(rubric)
    assert scoring.criterion_averages([], rubric) == {}
    assert scoring.overall_score({}, w) is None


def test_overall_is_weighted_mean_of_averages(rubric):
    w = scoring.normalise_weights(rubric)
    assert scoring.overall_score({"depth": 4.0, "tradeoffs": 2.0, "clarity": 2.0}, w) == 3.0
```

### File: `backend/tests/test_brain.py`

```python
import asyncio
from pathlib import Path

import pytest

from app.brain import MAX_CLARIFY, NUDGE_LINE, Brain, State
from app.lm.client import LMError
from app.models import AnalysisOutput, CheckOutput, CriterionScore, FlowOutput, GradeOutput, load_bank, load_rubric
from tests.fakes import lm as fake

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
PCM = b"\x00\x01" * 16000


def check(action="move_on", relevant=True, say=""):
    return CheckOutput(reason="r", relevant=relevant, action=action, say=say)


def grade(d=3, t=3, c=3, transcript="I would use a token bucket"):
    return GradeOutput(transcript=transcript, criteria=[
        CriterionScore(id="depth", score=d), CriterionScore(id="tradeoffs", score=t), CriterionScore(id="clarity", score=c),
    ])


@pytest.fixture(autouse=True)
def _reset():
    fake.reset()
    yield
    fake.reset()


@pytest.fixture
def brain():
    return Brain(load_bank(SAMPLES / "bank.json"), load_rubric(SAMPLES / "rubric.json"))


async def started(brain: Brain) -> Brain:
    line = await brain.next_line(b"")
    assert line.say.startswith(brain.bank.greeting) and brain.bank.questions[0].text in line.say
    assert brain.state == State.SESSION and brain.progress == (1, len(brain.bank.questions))
    return brain


async def test_greeting_comes_from_next_line(brain):
    await started(brain)
    assert fake.calls == []  # no model call for the greeting


async def test_nudge_returns_fixed_line_without_model(brain):
    await started(brain)
    assert (await brain.next_line(PCM, nudge=True)).say == NUDGE_LINE
    assert fake.calls == []


async def test_no_words_returns_empty_say(brain):
    await started(brain)
    assert (await brain.next_line(PCM, transcript_words=0)).say == ""
    assert (await brain.next_line(b"")).say == ""
    assert fake.calls == []


async def test_move_on_returns_flow_say_and_advances(brain):
    await started(brain)
    fake.push(check("move_on"))
    fake.push(FlowOutput(say="Thanks. Next, idempotency?"))
    line = await brain.next_line(PCM)
    assert line.say == "Thanks. Next, idempotency?" and not line.end
    assert brain.progress == (2, 5)
    assert {c["schema"] for c in fake.calls[:2]} == {"CheckOutput", "FlowOutput"}


async def test_follow_up_keeps_question_open_and_is_used_once(brain):
    await started(brain)
    fake.push(check("follow_up", say="Which algorithm?"))
    fake.push(FlowOutput(say="discarded"))
    line = await brain.next_line(PCM)
    assert line.say == "Which algorithm?" and brain.progress == (1, 5)
    assert brain.questions[0].followups == ["Which algorithm?"]
    # a second follow_up is treated as move_on
    fake.push(check("follow_up", say="And another?"))
    fake.push(FlowOutput(say="next q"))
    assert (await brain.next_line(PCM)).say == "next q"
    assert "Follow-ups left: 0" in fake.calls[2]["parts"][0]


async def test_clarify_capped_at_two(brain):
    await started(brain)
    for _ in range(MAX_CLARIFY):
        fake.push(check("clarify", relevant=False, say="Simpler words?"))
        fake.push(FlowOutput(say="x"))
        assert (await brain.next_line(PCM)).say == "Simpler words?"
    fake.push(check("clarify", relevant=False, say="Again?"))
    fake.push(FlowOutput(say="next q"))
    assert (await brain.next_line(PCM)).say == "next q"
    assert brain.questions[0].result.status == "no_answer"  # clarification requests are not answers


async def test_empty_say_with_follow_up_is_move_on(brain):
    await started(brain)
    fake.push(check("follow_up", say="   "))
    fake.push(FlowOutput(say="next q"))
    assert (await brain.next_line(PCM)).say == "next q"


async def test_irrelevant_answer_closes_with_lowest_score(brain):
    await started(brain)
    fake.push(check("move_on", relevant=False))  # "I don't know" / skip
    fake.push(FlowOutput(say="next q"))
    await brain.next_line(PCM)
    r = brain.questions[0].result
    assert r.status == "no_answer" and r.score == 1.0
    assert all(c.score == 1 for c in r.result.criteria)


async def test_check_failure_falls_back_to_move_on_with_raw_next_text(brain):
    await started(brain)
    fake.push(LMError("check down"))
    fake.push(LMError("flow down"))
    line = await brain.next_line(PCM)
    assert line.say == brain.bank.questions[1].text
    assert brain.progress == (2, 5)
    assert brain.questions[0].task is not None  # answer kept and grading started


async def test_last_question_returns_closing_with_end(brain):
    await started(brain)
    n = len(brain.bank.questions)
    for i in range(n):
        fake.push(check("move_on"))
        if i < n - 1:
            fake.push(FlowOutput(say=f"q{i + 2}"))
        fake.push(grade())
        line = await brain.next_line(PCM)
    assert line.say == brain.bank.closing and line.end
    assert brain.state == State.ANALYZING
    assert sum(c["schema"] == "FlowOutput" for c in fake.calls) == n - 1  # Flow skipped on the last question


async def test_record_asked_text_overwrites_from_output_transcript(brain):
    await started(brain)
    brain.record_asked_text("Hi there. How would you design a rate limiter for a public API?")
    assert brain.questions[0].asked_text.startswith("Hi there.")
    fake.push(check("follow_up", say="Planned follow-up?"))
    fake.push(FlowOutput(say="x"))
    await brain.next_line(PCM)
    brain.record_asked_text("Spoken follow-up?")
    assert brain.questions[0].followups == ["Spoken follow-up?"]


async def test_finish_awaits_grading_computes_scores_and_calls_hook(brain):
    await started(brain)
    graded = []
    brain.on_question_graded = lambda r: _append(graded, r)
    fake.push(check("move_on"))
    fake.push(FlowOutput(say="q2"))
    fake.push(grade(5, 3, 3))
    await brain.next_line(PCM)                    # q1 closes and grades; q2 opens
    fake.push(AnalysisOutput(summary="done"))
    report = await brain.finish("int-1")          # q2 still open: closed as no_answer
    assert brain.state == State.ABORTED            # ended early by the caller
    assert [r.status for r in report.questions] == ["graded", "no_answer"]
    assert report.questions[0].score == 4.0
    assert report.criteria == {"depth": 3.0, "tradeoffs": 2.0, "clarity": 2.0}
    assert report.overall_score == 2.5
    assert report.analysis.summary == "done"
    assert [r.position for r in graded] == [1]
    assert brain.questions[0].kept_clips == []   # audio dropped after grading


async def test_finish_marks_ungraded_and_excludes_from_averages(brain):
    await started(brain)
    fake.push(check("move_on"))
    fake.push(FlowOutput(say="q2"))
    fake.push(LMError("grader down"))
    await brain.next_line(PCM)
    fake.push(check("move_on"))
    fake.push(FlowOutput(say="q3"))
    fake.push(grade(4, 4, 4))
    await brain.next_line(PCM)
    fake.push(AnalysisOutput(summary="s"))
    report = await brain.finish("int-2")          # q3 open: closed as no_answer (all 1s)
    assert [r.status for r in report.questions] == ["ungraded", "graded", "no_answer"]
    assert report.questions[0].score is None
    assert report.criteria == {"depth": 2.5, "tradeoffs": 2.5, "clarity": 2.5}  # (4 + 1) / 2, ungraded excluded
    assert report.overall_score == 2.5


async def test_abandon_saves_landed_grades_runs_no_analysis(brain):
    await started(brain)
    graded = []

    async def hook(r):
        graded.append(r)

    brain.on_question_graded = hook
    fake.push(check("move_on"))
    fake.push(FlowOutput(say="next q"))
    fake.push(grade(4, 3, 3))                        # grading result for Q1
    await brain.next_line(PCM)                        # closes Q1 → background grading task
    await brain.abandon("ABORTED")
    assert brain.state == State.ABORTED
    assert [r.position for r in graded] == [1]
    assert not any(c["schema"] == "AnalysisOutput" for c in fake.calls)


async def test_finish_survives_analysis_failure(brain):
    await started(brain)
    fake.push(LMError("analysis down"))
    report = await brain.finish("int-3")
    assert "unavailable" in report.analysis.summary
    assert report.questions[0].status == "no_answer"   # open question closed with nothing


async def _append(lst, r):
    lst.append(r)
```

## Logging

Through `get_logger("brain")`, one line each for: state transitions (`state GREETING→SESSION`), each `next_line` (`q=2/5 nudge=False words=41 action=follow_up relevant=True check=812ms flow=905ms say="…"`), fallbacks taken (`check failed → move_on fallback`), question close (`close q=rate-limiter kept_answers=2 status=graded? grading started`), grading done (`graded q=rate-limiter score=3.25 2310ms`), `finish` (`finish awaited=5 ungraded=0 overall=3.4 analysis=1540ms`). Store per-question `check_ms`, `flow_ms`, `grade_ms` on `_QState` so the CLI can print a timing table.

## Acceptance Criteria

- [ ] Decision table matches the document: follow_up → Check's say (one per question); clarify → Check's say (max two, then move_on); move_on → Flow's say or `closing` after the last question with `end: true`
- [ ] Empty `say` with follow_up/clarify is treated as move_on
- [ ] Irrelevant/"I don't know"/skip/clarify-only closes with score 1 on every criterion and is counted in averages
- [ ] Check or Flow failure never stalls: raw next question text is used
- [ ] Grading runs in the background; failures mark `ungraded`, excluded from averages, audio dropped either way
- [ ] All arithmetic in `scoring.py` with floats and explicit empty handling
- [ ] `record_asked_text` stores what Live actually said
- [ ] All tests passing (`make test`)
- [ ] No type errors (`cd backend && mypy app` or `ruff check`)
- [ ] Brain logs every transition, decision, fallback, grading start/finish and the finish summary with durations
