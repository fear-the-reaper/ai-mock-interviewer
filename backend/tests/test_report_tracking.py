"""AMI-45: the report is the evaluation. analyze-v6 gets every earlier completed session (newest
first, capped at 20) and the open improvement areas; the report carries `tracking` as of its own
session (timeline, improved / not improved / new). Fake LM and fake Supabase only."""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.brain import Brain, State
from app.config import get_settings
from app.db import Db
from app.interview_model import bank_from_snapshot, build_snapshot
from app.lm.prompts import analyze as p_analyze
from app.models import (
    AddressedImprovementV5,
    AnalysisV5Output,
    ImprovementV5,
    ProgressOutputV5,
    load_rubric,
)
from app.progress import previous_attempt
from app.tracks import open_areas, short_date, tracking
from tests.fakes import lm as fake
from tests.fakes.supabase import FakeSupabase
from tests.test_api import bearer, client, db  # noqa: F401  (fixtures)
from tests.test_stages import PCM, timing

SAMPLES = Path(__file__).resolve().parents[1] / "samples"


@pytest.fixture(autouse=True)
def _reset(monkeypatch: pytest.MonkeyPatch) -> Any:
    for key in ("FLOW_PROMPT", "CHECK_PROMPT", "ANALYZE_PROMPT"):
        monkeypatch.delenv(key, raising=False)  # defaults: analyze-v6
    get_settings.cache_clear()
    fake.reset()
    yield
    fake.reset()
    get_settings.cache_clear()


def add_session(
    store: Db,
    sid: str,
    day: int,
    interview_id: int,
    title: str,
    analysis: dict[str, Any] | None,
    *,
    user: str = "user-1",
    score: float = 3.0,
    version: str = "analyze-v4",
    **report: Any,
) -> None:
    """A completed session with explicit times, and its report when `analysis` is given."""
    when = f"2026-10-{day:02d}T10:00:00+00:00"
    store.c.tables.setdefault("sessions", []).append(
        {
            "id": sid,
            "user_id": user,
            "interview_id": interview_id,
            "status": "COMPLETE",
            "interview_snapshot": {"title": title, "questions": []},
            "rubric_snapshot": {"criteria": [{"id": "structure", "name": "Structure"}]},
            "started_at": when,
            "ended_at": when,
            "created_at": when,
        }
    )
    if analysis is not None:
        store.c.tables.setdefault("reports", []).append(
            {
                "session_id": sid,
                "overall_score": score,
                "criteria": {"structure": score},
                "analysis": analysis,
                "prompt_version": version,
                **report,
            }
        )


# ---- all earlier sessions go in --------------------------------------------------------------


def test_every_earlier_session_goes_in_and_the_cap_applies(caplog: Any) -> None:
    from app.routes.call import _history

    store = Db(FakeSupabase())
    for d in range(1, 26):  # 25 completed sessions over four interviews
        add_session(
            store,
            f"s{d:02d}",
            d,
            d % 4 + 1,
            f"Interview {d % 4 + 1}",
            {"summary": "s", "improvements": [{"text": f"area {d}", "how_to_fix": "h"}]},
        )
    with caplog.at_level(logging.WARNING, logger="app.ws"):
        same, earlier = asyncio.run(_history(store, "user-1", 2, "current"))
    assert len(earlier) == 20 and [e["session_id"] for e in earlier][:3] == ["s25", "s24", "s23"]
    assert any("history capped" in r.message for r in caplog.records)
    assert {e["interview_id"] for e in same} == {2} and len(same) == 7  # all, for the deltas
    caplog.clear()
    small = Db(FakeSupabase())
    add_session(small, "a", 1, 1, "General", {"summary": "s"})
    with caplog.at_level(logging.WARNING, logger="app.ws"):
        assert len(asyncio.run(_history(small, "user-1", 1, "current"))[1]) == 1
    assert not any("capped" in r.message for r in caplog.records)


def _earlier() -> list[dict[str, Any]]:
    """History entries, newest first: an other-interview v4 session, a same-interview v4 one that
    resolved an older area, and the oldest same-interview v1 report."""
    rows = [
        (
            {
                "id": "c",
                "interview_id": 2,
                "ended_at": "2026-10-24T10:00:00+00:00",
                "interview_snapshot": {"title": "Backend"},
            },
            {
                "overall_score": 3.1,
                "criteria": {"structure": 3.0},
                "interview_summary": "Caching.",
                "analysis": {
                    "summary": "s",
                    "improvements": [
                        {
                            "id": "c:0",
                            "text": "Quantify results",
                            "how_to_fix": "h",
                            "continues": "a:0",
                            "status": "repeated",
                        }
                    ],
                },
            },
        ),
        (
            {
                "id": "b",
                "interview_id": 1,
                "ended_at": "2026-10-22T10:00:00+00:00",
                "interview_snapshot": {"title": "General"},
            },
            {
                "overall_score": 2.8,
                "criteria": {"structure": 2.5},
                "analysis": {
                    "summary": "s",
                    "interview_summary": "A migration.",
                    "improvements": [],
                    "progress": {
                        "addressed_previous_improvements": [
                            {"text": "Answer the question", "addressed": "yes", "evidence": "e"}
                        ]
                    },
                },
            },
        ),
        (
            {
                "id": "a",
                "interview_id": 1,
                "ended_at": "2026-10-20T10:00:00+00:00",
                "interview_snapshot": {"title": "General"},
            },
            {
                "overall_score": 2.6,
                "criteria": {"structure": 2.0},
                "analysis": {
                    "summary": "s",
                    "improvements": [  # analyze-v1: no ids, no status
                        {"text": "Quantify results", "how_to_fix": "h"},
                        {"text": "Answer the question", "how_to_fix": "h"},
                    ],
                },
            },
        ),
    ]
    return [previous_attempt(r, rep) for r, rep in rows]


def test_open_areas_leave_out_resolved_threads() -> None:
    areas = open_areas(_earlier())
    assert areas == [
        {
            "id": "c:0",
            "text": "Quantify results",
            "status": "open",
            "sessions_seen": 2,
            "last_seen": "2026-10-24",
        }
    ]


async def test_v6_input_has_every_earlier_session_and_the_open_areas(caplog: Any) -> None:
    earlier = _earlier()
    snap = build_snapshot(
        {"title": "General", "interviewer_persona": "Maya.", "tags": []},
        [{"id": 1, "question": "Tell me about a migration.", "key_points": ["k"], "tags": []}],
    )
    b = Brain(
        bank_from_snapshot(snap, opening="Hi. Tell me about a migration.", closing="Thanks."),
        load_rubric(SAMPLES / "rubric.json"),
        candidate_first_name="Sam",
        feedback_stage=True,
        previous_attempts=[e for e in reversed(earlier) if e["interview_id"] == 1],
        earlier_sessions=earlier,
    )
    b.interview_id = 1
    await b.next_line(b"")
    await b.next_line(PCM, transcript_words=6, timing=timing("We moved to the cloud."))
    assert b.state == State.ANALYZING
    fake.push(
        AnalysisV5Output(
            summary="s",
            improvements=[
                ImprovementV5(
                    text="Quantify results", how_to_fix="h", continues="c:0", status="improving"
                )
            ],
            progress=ProgressOutputV5(
                summary="Across all three earlier sessions…",
                addressed_previous_improvements=[
                    AddressedImprovementV5(id="c:0", addressed="partly", evidence="Two numbers.")
                ],
            ),
        )
    )
    with caplog.at_level(logging.INFO, logger="app.brain"):
        await b.prepare_feedback("now")
    report = b.report_ready
    assert report is not None and report.prompt_version == "analyze-v6"
    imp = report.analysis.improvements[0]
    assert (imp.id, imp.continues, imp.status) == ("now:0", "c:0", "improving")
    assert report.progress["summary"] == "Across all three earlier sessions…"
    call = [c for c in fake.calls if c["schema"] == "AnalysisV5Output"][-1]
    assert call["system"].startswith("# Who you are\nMaya.")
    payload = json.loads(call["parts"][0].split("\n", 1)[1])
    sessions = payload["earlier_sessions"]
    assert [s["date"] for s in sessions] == ["2026-10-24", "2026-10-22", "2026-10-20"]
    assert [s["same_interview"] for s in sessions] == [False, True, True]
    assert (
        sessions[0]["interview_summary"] == "Caching."
        and sessions[1]["interview_summary"] == "A migration."
    )
    assert sessions[0]["criteria_averages"] == {"structure": 3.0}
    assert sessions[2]["improvements"] == [
        {"id": "a:0", "text": "Quantify results", "status": "new"},
        {"id": "a:1", "text": "Answer the question", "status": "new"},
    ]
    assert "transcript" not in json.dumps(sessions)  # no transcripts of earlier sessions
    assert [a["id"] for a in payload["open_areas"]] == ["c:0"]
    assert "other_sessions" not in payload and "previous_improvements" not in payload
    line = next(r.message for r in caplog.records if r.message.startswith("history "))
    assert (
        "version=v6 same_interview=2 other_interviews=1 previous_improvements=3 open_areas=1"
        in line
    )


def test_v6_prompt_speaks_across_every_earlier_session() -> None:
    t = p_analyze.TASK_V6
    assert '"earlier_sessions"' in t and '"open_areas"' in t
    assert "compares with all the earlier ones,\n  across every interview, not only this one" in t
    assert 'one entry per item in "open_areas"' in t
    assert '"previous_attempts"' not in t and '"other_sessions"' not in t  # v5's inputs are gone
    assert t.count('"continues"') >= 2


# ---- tracking -----------------------------------------------------------------------------------


def _s(
    sid: str,
    day: int,
    improvements: list[dict],
    judged: list[dict] | None = None,
    interview: int = 1,
    score: float = 3.0,
) -> dict[str, Any]:
    return {
        "session_id": sid,
        "ended_at": f"2026-10-{day:02d}T10:00:00+00:00",
        "interview_id": interview,
        "title": f"Interview {interview}",
        "overall_score": score,
        "analysis": {
            "improvements": improvements,
            "progress": {"addressed_previous_improvements": judged or []},
        },
    }


def test_tracking_groups_improved_not_improved_and_new() -> None:
    sessions = [
        _s(
            "a",
            20,
            [{"text": "Be specific"}, {"text": "Answer the question"}, {"text": "Fewer fillers"}],
            score=2.6,
        ),
        _s(
            "b",
            22,
            [{"id": "b:0", "text": "Be specific", "continues": "a:0", "status": "repeated"}],
            judged=[{"id": "a:1", "addressed": "yes", "evidence": "Stayed on topic."}],
            interview=2,
            score=2.9,
        ),
        _s(
            "c",
            24,
            [
                {"id": "c:0", "text": "Be more specific", "continues": "b:0", "status": "repeated"},
                {"id": "c:1", "text": "Lead with the headline", "continues": None},
            ],
            judged=[{"id": "a:2", "addressed": "partly", "evidence": "Fewer at the start."}],
            score=3.3,
        ),
    ]
    t = tracking(sessions, "c")
    assert (t["sessions_compared"], t["interviews_compared"]) == (2, 2)
    assert [(e["session_id"], e["current"]) for e in t["timeline"]] == [
        ("a", False),
        ("b", False),
        ("c", True),
    ]
    assert t["timeline"][0] == {
        "session_id": "a",
        "ended_at": "2026-10-20T10:00:00+00:00",
        "interview_id": 1,
        "title": "Interview 1",
        "overall_score": 2.6,
        "current": False,
    }
    improved = {r["area"]: r for r in t["improved"]}
    assert [r["status"] for r in t["improved"]] == ["resolved", "improving"]  # resolved first
    assert improved["Answer the question"]["detail"] == "Resolved. Last came up on 20 Oct."
    assert improved["Answer the question"]["session_ids"] == ["a"]
    assert improved["Fewer fillers"]["detail"] == "Improving. Fewer at the start."
    assert improved["Fewer fillers"]["evidence"] == "Fewer at the start."
    [spec] = t["not_improved"]
    assert spec["area"] == "Be more specific" and spec["session_ids"] == ["a", "b", "c"]
    assert (spec["seen"], spec["of"], spec["interviews"], spec["improvement_index"]) == (3, 3, 2, 0)
    assert spec["detail"] == "Came up in 3 of 3 sessions, across 2 interviews. See area 1 below."
    [new] = t["new"]
    assert new["area"] == "Lead with the headline" and new["improvement_index"] == 1
    assert new["detail"] == "New this session. See area 2 below." and new["session_ids"] == ["c"]
    assert set(new) == {
        "id",
        "area",
        "status",
        "detail",
        "evidence",
        "seen",
        "of",
        "interviews",
        "session_ids",
        "improvement_index",
        "first_seen",
        "last_seen",
    }
    assert short_date("2026-10-03T00:00:00Z") == "3 Oct"


def test_an_open_area_not_raised_this_time_is_still_not_improved() -> None:
    sessions = [_s("a", 20, [{"text": "Be specific"}]), _s("b", 22, [])]
    t = tracking(sessions, "b")
    [row] = t["not_improved"]
    assert row["improvement_index"] is None and row["detail"] == "Came up in 1 of 2 sessions."
    assert t["new"] == [] and t["improved"] == []


# ---- the report endpoint ------------------------------------------------------------------------


def test_an_older_report_shows_tracking_as_of_its_own_date(client: TestClient, db: Db) -> None:  # noqa: F811
    add_session(
        db,
        "s1",
        20,
        1,
        "General",
        {"summary": "s", "improvements": [{"text": "Be specific", "how_to_fix": "h"}]},
        score=2.6,
        version="analyze-v1",
    )
    add_session(
        db,
        "s2",
        22,
        1,
        "General",
        {
            "summary": "s",
            "improvements": [
                {
                    "id": "s2:0",
                    "text": "Be specific",
                    "how_to_fix": "h",
                    "continues": "s1:0",
                    "status": "repeated",
                }
            ],
        },
        score=2.9,
        version="analyze-v5",
    )
    add_session(
        db,
        "s3",
        24,
        2,
        "Backend",
        {
            "summary": "s",
            "improvements": [],
            "progress": {
                "addressed_previous_improvements": [
                    {"id": "s2:0", "text": "Be specific", "addressed": "yes", "evidence": "e"}
                ]
            },
        },
        score=3.4,
        version="analyze-v6",
    )
    add_session(db, "other", 21, 1, "General", {"summary": "s"}, user="user-2")
    old = client.get("/api/sessions/s2/report", headers=bearer()).json()["tracking"]
    assert [e["session_id"] for e in old["timeline"]] == ["s1", "s2"]  # s3 came later
    assert old["timeline"][-1]["current"] is True and old["sessions_compared"] == 1
    [spec] = old["not_improved"]
    assert spec["session_ids"] == ["s1", "s2"] and spec["improvement_index"] == 0
    assert spec["detail"] == "Came up in 2 of 2 sessions. See area 1 below."
    assert old["improved"] == [] and old["new"] == []
    now = client.get("/api/sessions/s3/report", headers=bearer()).json()["tracking"]
    assert [e["session_id"] for e in now["timeline"]] == ["s1", "s2", "s3"]
    [resolved] = now["improved"]
    assert (
        resolved["status"] == "resolved"
        and resolved["detail"] == "Resolved. Last came up on 22 Oct."
    )
    assert now["not_improved"] == [] and now["interviews_compared"] == 2


def test_v1_v3_and_v4_reports_load_with_tracking(client: TestClient, db: Db) -> None:  # noqa: F811
    analyses = {
        "v1": ("analyze-v1", {"summary": "s", "improvements": [{"text": "A", "how_to_fix": "h"}]}),
        "v3": (
            "analyze-v3",
            {
                "summary": "s",
                "interview_summary": "x",
                "improvements": [{"text": "B", "how_to_fix": "h", "question_ids": ["1"]}],
                "progress": {"summary": "p"},
            },
        ),
        "v4": (
            "analyze-v4",
            {
                "summary": "s",
                "improvements": [
                    {"text": "C", "how_to_fix": "h", "why": "w", "steps": ["s"], "status": "new"}
                ],
                "criterion_notes": {"structure": "n"},
            },
        ),
    }
    for day, (sid, (version, analysis)) in enumerate(analyses.items(), 20):
        add_session(db, sid, day, 1, "General", analysis, version=version)
    for sid in analyses:
        body = client.get(f"/api/sessions/{sid}/report", headers=bearer()).json()
        assert body["analysis"]["improvements"][0]["id"] == f"{sid}:0"
        assert body["tracking"]["timeline"][-1]["session_id"] == sid
        assert body["tracking"]["new"][0]["improvement_index"] == 0  # first seen in this session
    last = client.get("/api/sessions/v4/report", headers=bearer()).json()["tracking"]
    # A (20 Oct) and B (21 Oct) are still open: equal counts, newest first
    assert [r["area"] for r in last["not_improved"]] == ["B", "A"]
    assert [r["area"] for r in last["new"]] == ["C"]
