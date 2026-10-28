"""All scoring arithmetic. Floats everywhere; empty sets handled explicitly."""

from __future__ import annotations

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
    # graded and no_answer count (no_answer carries the lowest grade);
    # ungraded is a system error and is excluded
    return [r for r in results if r.result is not None and r.status != "ungraded"]


def criterion_averages(results: list[QuestionResult], rubric: Rubric) -> dict[str, float]:
    out: dict[str, float] = {}
    counted = _counted(results)
    for c in rubric.criteria:
        scores = [
            cs.score
            for r in counted
            if r.result is not None
            for cs in r.result.criteria
            if cs.id == c.id
        ]
        if scores:
            out[c.id] = round(sum(scores) / len(scores), 2)
    return out


def overall_score(criteria_avg: dict[str, float], weights: dict[str, float]) -> float | None:
    pairs = [(weights[cid], avg) for cid, avg in criteria_avg.items() if cid in weights]
    if not pairs:
        return None
    w_sum = sum(w for w, _ in pairs)
    return None if w_sum == 0 else round(sum(w * a for w, a in pairs) / w_sum, 2)
