"""AMI-43: "Practise next" on the report, computed at read time: up to three library questions
(the caller's own plus starters) not asked in this session, ranked by how well their tags match
the questions behind the areas to improve, then the lowest-scoring questions."""

from __future__ import annotations

from typing import Any

MAX_SUGGESTIONS = 3
LOWEST_QUESTIONS = 2  # the tags of this many lowest-scoring questions are the second signal


def _text_key(text: str) -> str:
    return " ".join(text.casefold().split())


def practise_next(
    library: list[dict[str, Any]],
    snapshot_questions: list[dict[str, Any]],
    session_questions: list[dict[str, Any]],
    improvements: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """`library`: question rows (id, question, tags, created_at). `snapshot_questions`: the
    session's asked questions (id as text, question, tags). `session_questions`: graded rows
    (question_id, score). `improvements`: analysis.improvements (question_ids)."""
    tags_of = {str(q["id"]): set(q.get("tags") or []) for q in snapshot_questions}
    asked_ids = set(tags_of)
    asked_texts = {_text_key(q.get("question") or q.get("text") or "") for q in snapshot_questions}
    targets = [
        set().union(*(tags_of.get(str(qid), set()) for qid in imp.get("question_ids") or []))
        for imp in improvements
    ]
    scored = sorted(
        (r for r in session_questions if r.get("score") is not None),
        key=lambda r: (float(r["score"]), str(r.get("question_id"))),
    )
    weak = set().union(
        *(tags_of.get(str(r.get("question_id")), set()) for r in scored[:LOWEST_QUESTIONS])
    )
    ranked = []
    for q in library:
        if str(q["id"]) in asked_ids or _text_key(q.get("question") or "") in asked_texts:
            continue
        tags = set(q.get("tags") or [])
        overlaps = [len(tags & t) for t in targets]
        best = max(overlaps, default=0)
        target = overlaps.index(best) if best > 0 else None
        ranked.append(((-best, -len(tags & weak), str(q.get("created_at") or "")), q, target))
    # newest first among equals: sort the date key descending in a second, stable pass
    ranked.sort(key=lambda r: r[0][2], reverse=True)
    ranked.sort(key=lambda r: (r[0][0], r[0][1]))
    return [
        {
            "question_id": q["id"],
            "text": q["question"],
            "tags": list(q.get("tags") or []),
            "targets": target,
        }
        for _, q, target in ranked[:MAX_SUGGESTIONS]
    ]
