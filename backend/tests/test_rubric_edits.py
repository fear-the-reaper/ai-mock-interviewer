import pytest

from app.models import Criterion, Rubric
from app.rubric_edits import CriterionEdit, UnknownCriterion, apply_rubric_edits

R = Rubric(
    title="r",
    criteria=[
        Criterion(id="depth", name="Depth", weight=2, description="d"),
        Criterion(id="clarity", name="Clarity", weight=1, description="c"),
    ],
)


def test_edits_change_only_named_fields_and_keep_order() -> None:
    out = apply_rubric_edits(R, [CriterionEdit(id="depth", weight=3, description="deeper")])
    assert [c.id for c in out.criteria] == ["depth", "clarity"]
    assert out.criteria[0].weight == 3 and out.criteria[0].description == "deeper"
    assert out.criteria[0].name == "Depth"
    assert out.criteria[1] == R.criteria[1]
    assert R.criteria[0].weight == 2  # original untouched


def test_unknown_id_rejected() -> None:
    with pytest.raises(UnknownCriterion):
        apply_rubric_edits(R, [CriterionEdit(id="nope", weight=1)])


def test_weight_must_be_positive() -> None:
    with pytest.raises(ValueError):
        CriterionEdit(id="depth", weight=0)


def test_no_edits_is_identity() -> None:
    assert apply_rubric_edits(R, []) == R
