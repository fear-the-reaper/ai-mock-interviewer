from pathlib import Path

import pytest
from pydantic import ValidationError

from app.models import (
    AnalysisOutput,
    CheckOutput,
    Criterion,
    CriterionScore,
    GradeOutput,
    Question,
    QuestionBank,
    Report,
    Rubric,
    load_bank,
    load_rubric,
    lowest_grade,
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
        CheckOutput(reason="r", relevant=True, action="skip", say="")  # type: ignore[arg-type]


def test_score_bounds():
    with pytest.raises(ValidationError):
        CriterionScore(id="d", score=0)
    with pytest.raises(ValidationError):
        CriterionScore(id="d", score=6)
    assert CriterionScore(id="d", score=5).score == 5


def test_evidence_not_in_transcript_is_dropped():
    g = GradeOutput(
        transcript="I would use a token bucket per API key.",
        criteria=[
            CriterionScore(id="d", score=3, evidence=["token bucket per API key", "Redis counters"])
        ],
    )
    assert g.criteria[0].evidence == ["token bucket per API key"]


def test_lowest_grade_scores_one_everywhere():
    rubric = load_rubric(SAMPLES / "rubric.json")
    g = lowest_grade(rubric)
    assert [c.score for c in g.criteria] == [1, 1, 1]
    assert [c.id for c in g.criteria] == [c.id for c in rubric.criteria]


def test_report_round_trip():
    r = Report(
        interview_id="i1",
        overall_score=3.5,
        criteria={"depth": 3.5},
        questions=[],
        analysis=AnalysisOutput(summary="s"),
        prompt_version="analyze-v1",
    )
    assert Report.model_validate_json(r.model_dump_json()) == r
