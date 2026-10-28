"""Step-2 rubric edits: a per-criterion diff applied to the chosen rubric before it is snapshotted
onto the interview row (DECISIONS.md: `rubric_edits` is a diff list, not a full rubric)."""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.models import Criterion, Rubric


class CriterionEdit(BaseModel):
    id: str
    name: str | None = None
    description: str | None = None
    weight: float | None = Field(default=None, gt=0)


class UnknownCriterion(ValueError):
    pass


def apply_rubric_edits(rubric: Rubric, edits: list[CriterionEdit]) -> Rubric:
    """Edits change names, descriptions and weights only; ids and the set of criteria stay."""
    by_id = {c.id: c for c in rubric.criteria}
    for edit in edits:
        if edit.id not in by_id:
            raise UnknownCriterion(edit.id)
    out: list[Criterion] = []
    merged = {e.id: e for e in edits}
    for c in rubric.criteria:
        e: CriterionEdit | None = merged.get(c.id)
        if e is None:
            out.append(c)
            continue
        out.append(
            Criterion(
                id=c.id,
                name=e.name if e.name is not None else c.name,
                description=e.description if e.description is not None else c.description,
                weight=e.weight if e.weight is not None else c.weight,
            )
        )
    return Rubric(title=rubric.title, criteria=out)
