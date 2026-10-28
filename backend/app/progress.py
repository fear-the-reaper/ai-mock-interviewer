"""AMI-41: progression across attempts at the same interview. The model writes the progress text;
the backend computes every number: the overall and per-criterion deltas against the previous
attempt and against the first."""

from __future__ import annotations

from typing import Any

MAX_PREVIOUS_IN_PROMPT = 3


MAX_OTHER_SESSIONS = 5  # AMI-44 (analyze-v5): other recent completed sessions
MAX_EARLIER_SESSIONS = 20  # AMI-45 (analyze-v6): every earlier completed session, up to this cap


def improvement_id(session_id: str, index: int) -> str:
    """AMI-44: an improvement's stable id; derived the same way for reports that predate ids."""
    return f"{session_id}:{index}"


def stored_improvements(session_id: str, analysis: dict[str, Any] | None) -> list[dict[str, Any]]:
    """A report's improvements as {id, text, continues, status}; tolerant of every analysis
    version (v1 has text/how_to_fix only)."""
    out = []
    for i, imp in enumerate((analysis or {}).get("improvements") or []):
        if not isinstance(imp, dict) or not str(imp.get("text") or "").strip():
            continue
        out.append(
            {
                "id": str(imp.get("id") or improvement_id(session_id, i)),
                "text": str(imp["text"]).strip(),
                "continues": imp.get("continues") or None,
                "status": imp.get("status") or "new",
            }
        )
    return out


def criterion_names(rubric_snapshot: dict[str, Any] | None) -> dict[str, str]:
    """id → name from a session's rubric snapshot (empty when it has none)."""
    out: dict[str, str] = {}
    for c in (rubric_snapshot or {}).get("criteria") or []:
        if isinstance(c, dict) and c.get("id"):
            out[str(c["id"])] = str(c.get("name") or c["id"])
    return out


def previous_attempt(row: dict[str, Any], report: dict[str, Any] | None) -> dict[str, Any]:
    """One earlier completed session as the Brain keeps it (from the session and report rows).
    Tolerates legacy reports (analyze-v1) and criterion ids the current rubric does not have."""
    analysis = (report or {}).get("analysis") or {}
    sid = str(row["id"])
    items = stored_improvements(sid, analysis)
    return {
        "session_id": sid,
        "interview_id": row.get("interview_id"),
        "title": (row.get("interview_snapshot") or {}).get("title") or "Interview",
        "ended_at": row.get("ended_at"),
        "overall_score": (report or {}).get("overall_score"),
        "criteria": dict((report or {}).get("criteria") or {}),
        "criterion_names": criterion_names(row.get("rubric_snapshot")),
        "improvements": [i["text"] for i in items],
        "improvement_items": [
            {"id": i["id"], "text": i["text"], "status": i["status"]} for i in items
        ],
        # AMI-45: what was discussed (v3+ reports), and the analysis for the improvement track
        "interview_summary": str(
            (report or {}).get("interview_summary") or analysis.get("interview_summary") or ""
        ),
        "analysis": analysis,
    }


def prompt_other_sessions(others: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """AMI-44 analysis input: the other recent completed sessions, newest first (as given),
    capped at MAX_OTHER_SESSIONS: date, interview, scores (criteria by name), improvements."""
    out = []
    for o in others[:MAX_OTHER_SESSIONS]:
        names = o.get("criterion_names") or {}
        out.append(
            {
                "date": str(o.get("ended_at") or "")[:10] or None,
                "interview": o.get("title"),
                "overall_score": o.get("overall_score"),
                "criteria_averages": {
                    names.get(k, k): v for k, v in (o.get("criteria") or {}).items()
                },
                "improvements_suggested": list(o.get("improvements") or []),
            }
        )
    return out


def prompt_earlier_sessions(
    earlier: list[dict[str, Any]], interview_id: Any
) -> list[dict[str, Any]]:
    """AMI-45 analysis input: every earlier completed session (newest first, as given): date,
    interview (and whether it is this one), scores with criteria by name, what was discussed and
    the improvements suggested then with their ids and status. No transcripts."""
    out = []
    for e in earlier[:MAX_EARLIER_SESSIONS]:
        names = e.get("criterion_names") or {}
        out.append(
            {
                "date": str(e.get("ended_at") or "")[:10] or None,
                "interview": e.get("title"),
                "same_interview": interview_id is not None
                and e.get("interview_id") == interview_id,
                "overall_score": e.get("overall_score"),
                "criteria_averages": {
                    names.get(k, k): v for k, v in (e.get("criteria") or {}).items()
                },
                "interview_summary": e.get("interview_summary") or "",
                "improvements": [
                    {"id": i["id"], "text": i["text"], "status": i.get("status") or "new"}
                    for i in e.get("improvement_items") or []
                ],
            }
        )
    return out


def prompt_previous_improvements(
    same: list[dict[str, Any]], others: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """AMI-44: every improvement from the sessions in the input (the last three attempts at this
    interview and the other recent sessions), newest first, each with its stable id."""
    sessions = [*same[-MAX_PREVIOUS_IN_PROMPT:], *others[:MAX_OTHER_SESSIONS]]
    sessions.sort(key=lambda e: str(e.get("ended_at") or ""), reverse=True)
    out, seen = [], set()
    for e in sessions:
        for item in e.get("improvement_items") or []:
            if item["id"] in seen:
                continue
            seen.add(item["id"])
            out.append(
                {
                    "id": item["id"],
                    "text": item["text"],
                    "date": str(e.get("ended_at") or "")[:10] or None,
                    "interview": e.get("title"),
                }
            )
    return out


def prompt_attempts(previous: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The analysis input: up to the last three earlier attempts, oldest first."""
    out = []
    for p in previous[-MAX_PREVIOUS_IN_PROMPT:]:
        out.append(
            {
                "date": str(p.get("ended_at") or "")[:10] or None,
                "overall_score": p.get("overall_score"),
                "criteria_averages": p.get("criteria") or {},
                "improvements_suggested": p.get("improvements") or [],
            }
        )
    return out


def _diff(now: Any, then: Any) -> float | None:
    if now is None or then is None:
        return None
    return round(float(now) - float(then), 2)


def compute_deltas(
    overall: float | None, criteria: dict[str, float], previous: list[dict[str, Any]]
) -> dict[str, Any]:
    """{overall: {vs_previous, vs_first}, criteria: {id: {vs_previous, vs_first}}}; nulls when
    there is no earlier attempt (or no score to compare)."""
    last = previous[-1] if previous else {}
    first = previous[0] if previous else {}
    return {
        "overall": {
            "vs_previous": _diff(overall, last.get("overall_score")),
            "vs_first": _diff(overall, first.get("overall_score")),
        },
        "criteria": {
            cid: {
                "vs_previous": _diff(v, (last.get("criteria") or {}).get(cid)),
                "vs_first": _diff(v, (first.get("criteria") or {}).get(cid)),
            }
            for cid, v in criteria.items()
        },
    }
