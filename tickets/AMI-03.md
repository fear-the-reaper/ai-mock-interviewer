Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md

# AMI-03: Pydantic models, sample bank/rubric, validation tests (3 pts, blocked by: AMI-01)

**Agent:** backend-developer · **Wave:** 2 · **Risk:** Low

## Summary

Implement every Pydantic v2 model named in the Shared Contracts in `backend/app/models.py`, with the validation rules from the architecture document's "JSON formats" section (unique ids, at least one question and one criterion, weights above 0, scores 1–5, evidence quotes dropped when not in the transcript). Ship `samples/bank.json` (five or more questions) and `samples/rubric.json` (the three-criterion rubric from the document) and unit tests for validation.

## Implementation Steps

1. **Write `backend/app/models.py`**
   ```python
   from typing import Literal

   from pydantic import BaseModel, Field, field_validator, model_validator

   Action = Literal["move_on", "follow_up", "clarify"]
   QuestionStatus = Literal["graded", "no_answer", "ungraded"]


   def _unique_ids(items, what: str) -> None:
       ids = [i.id for i in items]
       if len(ids) != len(set(ids)):
           raise ValueError(f"{what} ids must be unique")


   class Question(BaseModel):
       id: str = Field(min_length=1)
       text: str = Field(min_length=1)
       key_points: list[str] = Field(default_factory=list)


   class QuestionBank(BaseModel):
       title: str
       greeting: str
       closing: str
       questions: list[Question] = Field(min_length=1)

       @model_validator(mode="after")
       def _ids(self):
           _unique_ids(self.questions, "question")
           return self


   class Criterion(BaseModel):
       id: str = Field(min_length=1)
       name: str
       weight: float = Field(gt=0)
       description: str


   class Rubric(BaseModel):
       title: str
       criteria: list[Criterion] = Field(min_length=1)

       @model_validator(mode="after")
       def _ids(self):
           _unique_ids(self.criteria, "criterion")
           return self


   class CheckOutput(BaseModel):
       reason: str
       relevant: bool
       action: Action
       say: str


   class FlowOutput(BaseModel):
       say: str


   class CriterionScore(BaseModel):
       id: str
       score: int = Field(ge=1, le=5)
       evidence: list[str] = Field(default_factory=list)
       reason: str = ""


   class GradeOutput(BaseModel):
       transcript: str
       criteria: list[CriterionScore]
       covered_points: list[str] = Field(default_factory=list)
       missed_points: list[str] = Field(default_factory=list)
       should_have_said: list[str] = Field(default_factory=list)
       avoid_saying: list[str] = Field(default_factory=list)

       @model_validator(mode="after")
       def _drop_unquoted_evidence(self):
           # "Each evidence quote must appear in the transcript; the backend drops any that don't."
           t = self.transcript.casefold()
           for c in self.criteria:
               c.evidence = [q for q in c.evidence if q and q.casefold() in t]
           return self


   class Improvement(BaseModel):
       text: str
       how_to_fix: str
       question_ids: list[str] = Field(default_factory=list)


   class AnalysisOutput(BaseModel):
       summary: str
       strengths: list[str] = Field(default_factory=list)
       improvements: list[Improvement] = Field(default_factory=list)
       say_more: list[str] = Field(default_factory=list)
       avoid_saying: list[str] = Field(default_factory=list)


   class DeliveryMetrics(BaseModel):
       answer_seconds: float = 0
       words: int = 0
       words_per_minute: float = 0
       time_to_first_word_s: float | None = None
       fillers_per_100_words: float = 0
       followups_needed: int = 0


   class QuestionResult(BaseModel):
       position: int
       question_id: str
       asked_text: str
       followups: list[str] = Field(default_factory=list)
       result: GradeOutput | None = None
       score: float | None = None
       metrics: DeliveryMetrics | None = None
       status: QuestionStatus
       prompt_version: str | None = None


   class Report(BaseModel):
       interview_id: str
       overall_score: float | None
       criteria: dict[str, float]
       questions: list[QuestionResult]
       analysis: AnalysisOutput
       prompt_version: str
   ```
   Add `lowest_grade(rubric, transcript="")` helper returning a `GradeOutput` with every criterion at score 1 (used by AMI-06 for closed-with-no-answer questions):
   ```python
   def lowest_grade(rubric: Rubric, transcript: str = "") -> GradeOutput:
       return GradeOutput(
           transcript=transcript,
           criteria=[CriterionScore(id=c.id, score=1, reason="no relevant answer") for c in rubric.criteria],
       )
   ```

2. **Write `backend/samples/rubric.json`** — exactly the rubric from the architecture document ("Backend mid-level", depth 2 / tradeoffs 1 / clarity 1).

3. **Write `backend/samples/bank.json`** — title "Backend Engineer (Mid-level)", the greeting and closing from the document, and these five questions with three key points each: `rate-limiter` (document's example), `idempotent-api` (idempotency keys, store result by key, safe retries), `db-index` (B-tree vs hash, composite column order, write cost), `caching` (cache-aside vs write-through, TTL/invalidation, stampede protection), `queue-retries` (at-least-once delivery, exponential backoff with jitter, dead-letter queue).

4. **Add a loader helper** at the bottom of `models.py`:
   ```python
   import json
   from pathlib import Path


   def load_bank(path: str | Path) -> QuestionBank:
       return QuestionBank.model_validate(json.loads(Path(path).read_text()))


   def load_rubric(path: str | Path) -> Rubric:
       return Rubric.model_validate(json.loads(Path(path).read_text()))
   ```

## Files to Modify

| File | Action | Description |
|------|--------|-------------|
| `backend/app/models.py` | Modify | All models, validators, `lowest_grade`, loaders |
| `backend/samples/bank.json` | Create | Five-question sample bank |
| `backend/samples/rubric.json` | Create | Three-criterion rubric |
| `backend/tests/test_models.py` | Create | Validation tests |

## Tests

### File: `backend/tests/test_models.py`

```python
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.models import (
    AnalysisOutput, CheckOutput, Criterion, CriterionScore, GradeOutput, Question, QuestionBank,
    Report, Rubric, load_bank, load_rubric, lowest_grade,
)

SAMPLES = Path(__file__).resolve().parents[1] / "samples"


def q(i: str) -> Question:
    return Question(id=i, text=f"Question {i}?", key_points=["a", "b"])


def test_samples_load_and_have_five_questions():
    bank = load_bank(SAMPLES / "bank.json")
    rubric = load_rubric(SAMPLES / "rubric.json")
    assert len(bank.questions) >= 5
    assert bank.greeting and bank.closing
    assert {c.id for c in rubric.criteria} == {"depth", "tradeoffs", "clarity"}


def test_bank_requires_a_question():
    with pytest.raises(ValidationError):
        QuestionBank(title="t", greeting="g", closing="c", questions=[])


def test_bank_rejects_duplicate_ids():
    with pytest.raises(ValidationError, match="unique"):
        QuestionBank(title="t", greeting="g", closing="c", questions=[q("x"), q("x")])


def test_rubric_requires_a_criterion_and_positive_weight():
    with pytest.raises(ValidationError):
        Rubric(title="r", criteria=[])
    with pytest.raises(ValidationError):
        Criterion(id="d", name="Depth", weight=0, description="x")
    with pytest.raises(ValidationError):
        Criterion(id="d", name="Depth", weight=-1, description="x")


def test_rubric_rejects_duplicate_ids():
    c = Criterion(id="d", name="Depth", weight=1, description="x")
    with pytest.raises(ValidationError, match="unique"):
        Rubric(title="r", criteria=[c, c.model_copy()])


def test_check_output_action_enum():
    CheckOutput(reason="r", relevant=True, action="move_on", say="")
    with pytest.raises(ValidationError):
        CheckOutput(reason="r", relevant=True, action="skip", say="")


def test_score_bounds():
    with pytest.raises(ValidationError):
        CriterionScore(id="d", score=0)
    with pytest.raises(ValidationError):
        CriterionScore(id="d", score=6)
    assert CriterionScore(id="d", score=5).score == 5


def test_evidence_not_in_transcript_is_dropped():
    g = GradeOutput(
        transcript="I would use a token bucket per API key.",
        criteria=[CriterionScore(id="d", score=3, evidence=["token bucket per API key", "Redis counters"])],
    )
    assert g.criteria[0].evidence == ["token bucket per API key"]


def test_lowest_grade_scores_one_everywhere():
    rubric = load_rubric(SAMPLES / "rubric.json")
    g = lowest_grade(rubric)
    assert [c.score for c in g.criteria] == [1, 1, 1]
    assert [c.id for c in g.criteria] == [c.id for c in rubric.criteria]


def test_report_round_trip():
    r = Report(
        interview_id="i1", overall_score=3.5, criteria={"depth": 3.5},
        questions=[], analysis=AnalysisOutput(summary="s"), prompt_version="analyze-v1",
    )
    assert Report.model_validate_json(r.model_dump_json()) == r
```

## Acceptance Criteria

- [ ] Every model in Shared Contracts exists with the listed fields
- [ ] Validation: unique ids, ≥1 question, ≥1 criterion, weight > 0, score 1–5, action enum
- [ ] Evidence quotes absent from the transcript are dropped on validation
- [ ] `samples/bank.json` has ≥5 questions; `samples/rubric.json` matches the document
- [ ] All tests passing (`make test`)
- [ ] No type errors (`cd backend && mypy app` or `ruff check`)
