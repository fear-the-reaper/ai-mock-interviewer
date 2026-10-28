Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md

# AMI-05: Check, Flow, Grade, Analyze modules (5 pts, blocked by: AMI-03, AMI-04)

**Agent:** backend-developer · **Wave:** 3 · **Risk:** Medium

## Summary

Four thin async modules under `app/lm/` that fill the prompt templates from AMI-04, attach audio, call `lm.client.call` with the right schema and temperature (Check and Flow 0.2; grading and analysis 0), and return validated models. They contain no interview logic: the Brain (AMI-06) decides what to do with the outputs. Grading also computes delivery metrics from transcript-chunk timings, with no model involved.

## Implementation Steps

1. **`backend/app/lm/check.py`**
   ```python
   from app.lm import client
   from app.lm.client import AudioPart
   from app.lm.prompts import check as prompt
   from app.models import CheckOutput, Question

   TEMPERATURE = 0.2


   async def run_check(
       question: Question, asked_text: str, followups_asked: list[str], answer_pcm: bytes
   ) -> CheckOutput:
       followups_left = 0 if followups_asked else 1
       text = prompt.user(asked_text, question.key_points, followups_asked, followups_left)
       return await client.call(prompt.SYSTEM, [text, AudioPart(answer_pcm)], CheckOutput, TEMPERATURE)
   ```
   `followups_asked` holds only follow-ups (not clarifications); the Brain tracks that.

2. **`backend/app/lm/flow.py`**
   ```python
   from app.lm import client
   from app.lm.client import AudioPart
   from app.lm.prompts import flow as prompt
   from app.models import FlowOutput

   TEMPERATURE = 0.2


   async def run_flow(
       bank_title: str,
       asked_so_far: list[str],
       earlier_transcripts: list[tuple[int, str]],
       current_asked_text: str,
       answer_pcm: bytes,
       next_question_text: str,
   ) -> FlowOutput:
       before, after = prompt.user(bank_title, asked_so_far, earlier_transcripts, current_asked_text, next_question_text)
       return await client.call(prompt.SYSTEM, [before, AudioPart(answer_pcm), after], FlowOutput, TEMPERATURE)
   ```

3. **`backend/app/lm/grade.py`** — the model call plus the metric arithmetic.
   ```python
   import re
   from dataclasses import dataclass, field

   from app.config import get_settings
   from app.lm import client
   from app.lm.client import AudioPart
   from app.lm.prompts import grade as prompt
   from app.models import DeliveryMetrics, GradeOutput, Question, Rubric

   TEMPERATURE = 0.0
   FILLERS = {"um", "uh", "er", "ah", "like", "you know", "basically", "actually", "sort of", "kind of"}


   @dataclass
   class TranscriptChunk:
       text: str
       at: float  # seconds since the question's turn started (monotonic-based)


   @dataclass
   class AnswerTiming:
       """What the Call/Brain recorded for one question, used for delivery metrics."""
       question_asked_at: float            # when Live finished saying the question (playback_done)
       chunks: list[TranscriptChunk] = field(default_factory=list)
       answer_seconds: float = 0.0         # total duration of kept audio (len(pcm) / 32000)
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
           answer_seconds=round(secs, 2), words=words, words_per_minute=round(wpm, 1),
           time_to_first_word_s=None if ttfw is None else round(max(ttfw, 0.0), 2),
           fillers_per_100_words=round(fillers, 1), followups_needed=timing.followups_needed,
       )


   async def run_grade(
       question: Question, asked_text: str, followups: list[str], rubric: Rubric, clips: list[bytes]
   ) -> GradeOutput:
       text = prompt.user(
           asked_text, followups, question.key_points,
           [(c.id, c.name, c.description) for c in rubric.criteria],
       )
       parts: list[str | AudioPart] = [text, *[AudioPart(c) for c in clips]]
       out = await client.call(
           prompt.SYSTEM, parts, GradeOutput, TEMPERATURE, timeout_s=get_settings().GRADE_TIMEOUT_S
       )
       return _align(out, rubric)


   def _align(out: GradeOutput, rubric: Rubric) -> GradeOutput:
       """Guarantee one CriterionScore per rubric criterion, in rubric order; missing ones score 1."""
       by_id = {c.id: c for c in out.criteria}
       from app.models import CriterionScore
       out.criteria = [by_id.get(c.id) or CriterionScore(id=c.id, score=1, reason="missing from grader") for c in rubric.criteria]
       return out
   ```
   `GRADE_TIMEOUT_S` (60 s) and two retries come from the document's end-of-interview rule.

4. **`backend/app/lm/analyze.py`**
   ```python
   import json

   from app.lm import client
   from app.lm.prompts import analyze as prompt
   from app.models import AnalysisOutput, QuestionResult

   TEMPERATURE = 0.0


   async def run_analyze(
       questions: list[QuestionResult], criteria_avg: dict[str, float], overall: float | None
   ) -> AnalysisOutput:
       payload = {
           "overall_score": overall,
           "criteria_averages": criteria_avg,
           "questions": [q.model_dump(mode="json") for q in questions],
       }
       return await client.call(
           prompt.SYSTEM, [prompt.user(json.dumps(payload, indent=1))], AnalysisOutput, TEMPERATURE
       )
   ```

5. **Fallback behaviour is the caller's job.** These modules let `LMError` propagate; AMI-06 catches it and applies "fall back to the bank's raw next question text" / mark `ungraded`.

## Files to Modify

| File | Action | Description |
|------|--------|-------------|
| `backend/app/lm/check.py` | Modify | `run_check` |
| `backend/app/lm/flow.py` | Modify | `run_flow` |
| `backend/app/lm/grade.py` | Modify | `run_grade`, `metrics`, `count_fillers`, `AnswerTiming` |
| `backend/app/lm/analyze.py` | Modify | `run_analyze` |
| `backend/tests/test_lm_modules.py` | Create | Tests below |

## Tests

### File: `backend/tests/test_lm_modules.py`

```python
from pathlib import Path

import pytest

from app.lm.analyze import run_analyze
from app.lm.check import run_check
from app.lm.client import AudioPart, LMError
from app.lm.flow import run_flow
from app.lm.grade import AnswerTiming, TranscriptChunk, count_fillers, metrics, run_grade
from app.models import (
    AnalysisOutput, CheckOutput, CriterionScore, FlowOutput, GradeOutput, QuestionResult,
    load_bank, load_rubric,
)
from tests.fakes import lm as fake

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
PCM = b"\x00\x01" * 16000  # 1 s


@pytest.fixture(autouse=True)
def _reset():
    fake.reset()
    yield
    fake.reset()


@pytest.fixture
def bank():
    return load_bank(SAMPLES / "bank.json")


@pytest.fixture
def rubric():
    return load_rubric(SAMPLES / "rubric.json")


async def test_check_fills_prompt_and_uses_temperature_02(bank):
    fake.push(CheckOutput(reason="vague", relevant=True, action="follow_up", say="Which algorithm?"))
    out = await run_check(bank.questions[0], "How would you design a rate limiter?", [], PCM)
    assert out.action == "follow_up"
    c = fake.calls[0]
    assert c["temperature"] == 0.2
    assert "Follow-ups left: 1" in c["parts"][0]
    assert isinstance(c["parts"][1], AudioPart) and c["parts"][1].pcm16 == PCM


async def test_check_zero_followups_left_after_one(bank):
    await run_check(bank.questions[0], "asked", ["Which algorithm?"], PCM)
    assert "Follow-ups left: 0" in fake.calls[0]["parts"][0]
    assert "Follow-ups already asked on this question: Which algorithm?" in fake.calls[0]["parts"][0]


async def test_flow_puts_audio_between_text_parts():
    fake.push(FlowOutput(say="Thanks. Next, how do you keep an API idempotent?"))
    out = await run_flow("Backend", ["Q1 asked"], [(1, "I said things")], "Q1 asked", PCM, "Q2 text")
    assert "idempotent" in out.say
    parts = fake.calls[0]["parts"]
    assert isinstance(parts[0], str) and isinstance(parts[1], AudioPart) and isinstance(parts[2], str)
    assert "Q1: I said things" in parts[0]
    assert "Next question to ask (keep its meaning): Q2 text" in parts[2]
    assert fake.calls[0]["temperature"] == 0.2


async def test_grade_sends_all_clips_at_temperature_zero(bank, rubric):
    await run_grade(bank.questions[0], "asked", ["fu1"], rubric, [PCM, PCM])
    c = fake.calls[0]
    assert c["temperature"] == 0.0
    assert sum(isinstance(p, AudioPart) for p in c["parts"]) == 2
    assert "depth (Technical depth)" in c["parts"][0]
    assert "- fu1" in c["parts"][0]


async def test_grade_aligns_missing_criteria_to_score_one(bank, rubric):
    fake.push(GradeOutput(transcript="t", criteria=[CriterionScore(id="depth", score=4)]))
    out = await run_grade(bank.questions[0], "asked", [], rubric, [PCM])
    assert [c.id for c in out.criteria] == ["depth", "tradeoffs", "clarity"]
    assert [c.score for c in out.criteria] == [4, 1, 1]


async def test_grade_propagates_lm_error(bank, rubric):
    fake.push(LMError("down"))
    with pytest.raises(LMError):
        await run_grade(bank.questions[0], "asked", [], rubric, [PCM])


async def test_analyze_payload_has_scores_and_temperature_zero():
    q = QuestionResult(position=1, question_id="rate-limiter", asked_text="a", status="graded", score=3.5)
    fake.push(AnalysisOutput(summary="You did fine."))
    out = await run_analyze([q], {"depth": 3.5}, 3.5)
    assert out.summary == "You did fine."
    assert fake.calls[0]["temperature"] == 0.0
    assert '"overall_score": 3.5' in fake.calls[0]["parts"][0]
    assert '"rate-limiter"' in fake.calls[0]["parts"][0]


def test_count_fillers():
    assert count_fillers("Um, I'd use, like, a token bucket, you know.") == 3
    assert count_fillers("Token bucket.") == 0


def test_metrics_arithmetic():
    timing = AnswerTiming(
        question_asked_at=10.0,
        chunks=[TranscriptChunk("", 10.5), TranscriptChunk("I'd use", 12.0), TranscriptChunk("a bucket", 13.0)],
        answer_seconds=30.0, followups_needed=1,
    )
    m = metrics("um I'd use a token bucket", timing)
    assert m.words == 6
    assert m.words_per_minute == 12.0
    assert m.time_to_first_word_s == 2.0
    assert m.fillers_per_100_words == pytest.approx(16.7, abs=0.1)
    assert m.followups_needed == 1


def test_metrics_empty_sets_do_not_divide_by_zero():
    m = metrics("", AnswerTiming(question_asked_at=0.0))
    assert m.words == 0 and m.words_per_minute == 0 and m.fillers_per_100_words == 0
    assert m.time_to_first_word_s is None
```

## Logging

`run_check`, `run_flow`, `run_grade`, `run_analyze` use `call_timed` and return `(output, LMTiming)` so callers can log and tabulate. Keep plain-output convenience wrappers if the tests here call the un-timed form.

## Acceptance Criteria

- [ ] `run_check`/`run_flow` call at temperature 0.2; `run_grade`/`run_analyze` at 0
- [ ] Audio is attached as `AudioPart` in the position the document's user turn shows
- [ ] `run_grade` sends every kept clip and returns one score per rubric criterion in rubric order
- [ ] Delivery metrics (length, WPM, time to first word, fillers/100 words, follow-ups) computed with floats and explicit empty handling
- [ ] `LMError` propagates to the caller (no swallowed failures)
- [ ] All tests passing (`make test`)
- [ ] No type errors (`cd backend && mypy app` or `ruff check`)
- [ ] Each thought-process function returns its `LMTiming`
