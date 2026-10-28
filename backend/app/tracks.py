"""AMI-44/45: a proper track of improvement areas across every completed session. The analysis
says which earlier improvement each new one continues and judges the earlier ones; this module
chains them into threads, works out each thread's status from the later judgements, and groups
them for the report's `tracking` (as of one session). Pure functions; no model calls; every
number and every `detail` line is built here."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from app.progress import stored_improvements

STATUS_ORDER = {"open": 0, "improving": 1, "resolved": 2}


def _norm(text: str) -> str:
    return " ".join(text.casefold().split())


def short_date(when: Any) -> str:
    """ "23 Oct" from an ISO timestamp ("" when there is none)."""
    try:
        d = datetime.fromisoformat(str(when).replace("Z", "+00:00"))
    except ValueError:
        return str(when or "")[:10]
    return f"{d.day} {d.strftime('%b')}"


def build_threads(sessions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """`sessions`: completed sessions, oldest first, each {session_id, ended_at, interview_id,
    title, analysis}. Returns the threads, open first, then improving, then resolved; newest
    last_seen first within a status. Each thread carries its latest later judgement."""
    threads: list[dict[str, Any]] = []
    thread_of: dict[str, dict[str, Any]] = {}  # improvement id → its thread
    texts: list[tuple[str, str]] = []  # (normalised text, improvement id), oldest first
    judged: dict[str, list[dict[str, Any]]] = {}  # improvement id → judgements, oldest first
    continued: set[str] = set()
    for s in sessions:
        sid = str(s["session_id"])
        analysis = s.get("analysis") or {}
        # judgements of earlier improvements made in this session (by id, else by text)
        for a in (analysis.get("progress") or {}).get("addressed_previous_improvements") or []:
            target = a.get("id") or next(
                (iid for t, iid in reversed(texts) if t == _norm(str(a.get("text") or ""))), None
            )
            if target and target in thread_of and a.get("addressed") in ("yes", "partly", "no"):
                judged.setdefault(target, []).append(
                    {
                        "ended_at": str(s.get("ended_at") or ""),
                        "session_id": sid,
                        "addressed": a["addressed"],
                        "evidence": str(a.get("evidence") or "").strip() or None,
                    }
                )
        for item in stored_improvements(sid, analysis):
            entry = {
                "session_id": sid,
                "ended_at": s.get("ended_at"),
                "interview_id": s.get("interview_id"),
                "title": s.get("title"),
                "improvement_id": item["id"],
                "text": item["text"],
                "status": item["status"],
            }
            parent = item["continues"]
            if parent and parent in thread_of:
                thread = thread_of[parent]
                continued.add(parent)
            else:
                thread = {"id": item["id"], "sessions": []}
                threads.append(thread)
            thread["sessions"].append(entry)
            thread_of[item["id"]] = thread
            texts.append((_norm(item["text"]), item["id"]))
    out = []
    for t in threads:
        last = t["sessions"][-1]
        later = [
            j
            for j in judged.get(last["improvement_id"], [])
            if j["ended_at"] > str(last["ended_at"] or "")
        ]
        verdict = later[-1] if later else None
        if last["improvement_id"] not in continued and verdict and verdict["addressed"] == "yes":
            status = "resolved"
        elif (verdict and verdict["addressed"] == "partly") or last["status"] == "improving":
            status = "improving"
        else:
            status = "open"
        out.append(
            {
                "id": t["id"],
                "area": last["text"],
                "status": status,
                "first_seen": t["sessions"][0]["ended_at"],
                "last_seen": last["ended_at"],
                "sessions": t["sessions"],
                "judgement": verdict,
            }
        )
    out.sort(key=lambda t: str(t["last_seen"] or ""), reverse=True)
    out.sort(key=lambda t: STATUS_ORDER[t["status"]])
    return out


def open_areas(earlier: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """AMI-45 analysis input: the improvement areas still open or improving across the earlier
    sessions (history entries, any order), each with the id of its latest improvement, which the
    model judges and may continue."""
    sessions = sorted(
        (
            {
                "session_id": e["session_id"],
                "ended_at": e.get("ended_at"),
                "interview_id": e.get("interview_id"),
                "title": e.get("title"),
                "analysis": e.get("analysis") or {},
            }
            for e in earlier
        ),
        key=lambda s: str(s["ended_at"] or ""),
    )
    out = []
    for t in build_threads(sessions):
        if t["status"] == "resolved":
            continue
        last = t["sessions"][-1]
        out.append(
            {
                "id": last["improvement_id"],
                "text": t["area"],
                "status": t["status"],
                "sessions_seen": len({e["session_id"] for e in t["sessions"]}),
                "last_seen": str(t["last_seen"] or "")[:10] or None,
            }
        )
    return out


def public_threads(threads: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The threads as `GET /me/progress` returns them (AMI-44's pinned shape)."""
    return [{k: v for k, v in t.items() if k != "judgement"} for t in threads]


def tracking(sessions: list[dict[str, Any]], current_id: str) -> dict[str, Any]:
    """AMI-45: the report's `tracking` as of `current_id`. `sessions`: the caller's completed
    sessions up to and including this one, oldest first (later ones must already be left out),
    each {session_id, ended_at, interview_id, title, overall_score, analysis}."""
    current_id = str(current_id)
    threads = build_threads(sessions)
    total = len(sessions)
    current_items = {
        i["id"]: n
        for n, i in enumerate(
            stored_improvements(
                current_id,
                next(
                    (s.get("analysis") for s in sessions if str(s["session_id"]) == current_id), {}
                ),
            )
        )
    }
    improved, not_improved, new = [], [], []
    for t in threads:
        ids = [str(e["session_id"]) for e in t["sessions"]]
        session_ids = list(dict.fromkeys(ids))
        interviews = {e["interview_id"] for e in t["sessions"] if e["interview_id"] is not None}
        n_interviews = len(interviews) or 1
        index = next(
            (
                current_items[e["improvement_id"]]
                for e in t["sessions"]
                if e["improvement_id"] in current_items
            ),
            None,
        )
        evidence = (t["judgement"] or {}).get("evidence")
        seen = len(session_ids)
        count = f"Came up in {seen} of {total} sessions"
        if n_interviews > 1:
            count += f", across {n_interviews} interviews"
        see = f" See area {index + 1} below." if index is not None else ""
        if t["status"] == "resolved":
            detail = f"Resolved. Last came up on {short_date(t['last_seen'])}."
        elif t["status"] == "improving":
            detail = f"Improving. {evidence}" if evidence else f"Improving. {count}."
            detail += see
        elif session_ids == [current_id]:
            detail = "New this session." + see
        else:
            detail = f"{count}." + (f" {evidence}" if evidence else "") + see
        row = {
            "id": t["id"],
            "area": t["area"],
            "status": t["status"],
            "detail": detail.strip(),
            "evidence": evidence,
            "seen": seen,
            "of": total,
            "interviews": n_interviews,
            "session_ids": session_ids,
            "improvement_index": index,
            "first_seen": t["first_seen"],
            "last_seen": t["last_seen"],
        }
        if t["status"] in ("resolved", "improving"):
            improved.append(row)
        elif session_ids == [current_id]:
            new.append(row)
        else:
            not_improved.append(row)
    improved.sort(key=lambda r: str(r["last_seen"] or ""), reverse=True)
    improved.sort(key=lambda r: 0 if r["status"] == "resolved" else 1)
    not_improved.sort(key=lambda r: str(r["last_seen"] or ""), reverse=True)
    not_improved.sort(key=lambda r: -r["seen"])
    new.sort(key=lambda r: (r["improvement_index"] is None, r["improvement_index"] or 0))
    timeline = [
        {
            "session_id": str(s["session_id"]),
            "ended_at": s.get("ended_at"),
            "interview_id": s.get("interview_id"),
            "title": s.get("title"),
            "overall_score": s.get("overall_score"),
            "current": str(s["session_id"]) == current_id,
        }
        for s in sessions
    ]
    interviews_all = {s.get("interview_id") for s in sessions if s.get("interview_id") is not None}
    return {
        "sessions_compared": max(0, total - 1),
        "interviews_compared": len(interviews_all),
        "timeline": timeline,
        "improved": improved,
        "not_improved": not_improved,
        "new": new,
    }
