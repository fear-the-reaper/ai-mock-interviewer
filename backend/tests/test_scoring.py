import pytest

from app import scoring
from app.models import Criterion, CriterionScore, GradeOutput, QuestionResult, Rubric


@pytest.fixture
def rubric():
    return Rubric(
        title="r",
        criteria=[
            Criterion(id="depth", name="D", weight=2, description="x"),
            Criterion(id="tradeoffs", name="T", weight=1, description="x"),
            Criterion(id="clarity", name="C", weight=1, description="x"),
        ],
    )


def grade(d, t, c):
    return GradeOutput(
        transcript="t",
        criteria=[
            CriterionScore(id="depth", score=d),
            CriterionScore(id="tradeoffs", score=t),
            CriterionScore(id="clarity", score=c),
        ],
    )


def qr(pos, g, status="graded"):
    return QuestionResult(
        position=pos, question_id=f"q{pos}", asked_text="a", result=g, status=status
    )


def test_normalise_weights(rubric):
    assert scoring.normalise_weights(rubric) == {"depth": 0.5, "tradeoffs": 0.25, "clarity": 0.25}


def test_question_score_weighted_mean(rubric):
    w = scoring.normalise_weights(rubric)
    assert scoring.question_score(grade(5, 1, 1).criteria, w) == 3.0
    assert scoring.question_score(grade(1, 1, 1).criteria, w) == 1.0
    assert scoring.question_score(grade(4, 3, 2).criteria, w) == 3.25


def test_question_score_empty_is_none(rubric):
    w = scoring.normalise_weights(rubric)
    assert scoring.question_score([], w) is None
    assert scoring.question_score([CriterionScore(id="unknown", score=5)], w) is None


def test_criterion_averages_use_floats_and_include_no_answer(rubric):
    results = [qr(1, grade(4, 4, 4)), qr(2, grade(1, 1, 1), "no_answer"), qr(3, grade(3, 2, 5))]
    avg = scoring.criterion_averages(results, rubric)
    assert avg == {"depth": 2.67, "tradeoffs": 2.33, "clarity": 3.33}


def test_ungraded_excluded_from_averages(rubric):
    results = [qr(1, grade(4, 4, 4)), qr(2, None, "ungraded")]
    assert scoring.criterion_averages(results, rubric) == {
        "depth": 4.0,
        "tradeoffs": 4.0,
        "clarity": 4.0,
    }


def test_empty_results_give_no_scores(rubric):
    w = scoring.normalise_weights(rubric)
    assert scoring.criterion_averages([], rubric) == {}
    assert scoring.overall_score({}, w) is None


def test_overall_is_weighted_mean_of_averages(rubric):
    w = scoring.normalise_weights(rubric)
    assert scoring.overall_score({"depth": 4.0, "tradeoffs": 2.0, "clarity": 2.0}, w) == 3.0
