"""AMI-44: the analysis sees every earlier session (legacy ones linked by migration 0005) and keeps
a track of improvement areas: stable ids, `continues`, threads, and GET /me/progress. Fake LM and
fake Supabase only."""

from __future__ import annotations

import asyncio
import json
import logging
import re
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
    AnalysisOutput,
    AnalysisV5Output,
    Improvement,
    ImprovementV5,
    ProgressOutputV5,
    Report,
    load_rubric,
)
from app.progress import (
    compute_deltas,
    previous_attempt,
    prompt_other_sessions,
    prompt_previous_improvements,
    stored_improvements,
)
from app.tracks import build_threads
from tests.fakes import lm as fake
from tests.fakes.supabase import FakeSupabase
from tests.test_api import bearer, client, db  # noqa: F401  (fixtures)
from tests.test_stages import PCM, timing

BACKEND = Path(__file__).resolve().parents[1]
SAMPLES = BACKEND / "samples"


@pytest.fixture(autouse=True)
def _reset(monkeypatch: pytest.MonkeyPatch) -> Any:
    for key in ("FLOW_PROMPT", "CHECK_PROMPT", "ANALYZE_PROMPT"):
        monkeypatch.delenv(key, raising=False)  # defaults: analyze-v5
    get_settings.cache_clear()
    fake.reset()
    yield
    fake.reset()
    get_settings.cache_clear()


# ---- migration 0005 -----------------------------------------------------------------------------


def test_migration_0005_links_only_null_sessions_with_one_match() -> None:
    sql = (BACKEND / "supabase" / "migrations" / "0005_link_legacy_sessions.sql").read_text()
    code = re.sub(r"[ \t]+", " ", re.sub(r"--[^\n]*", "", sql))
    assert code.count("update public.sessions s") == 2
    assert code.count("where s.id = m.session_id and s.interview_id is null;") == 2
    assert code.count("having count(*) = 1") == 2
    assert "i.owner_id = s2.user_id and i.title = s2.interview_snapshot->>'title'" in code
    assert "i.owner_id is null and i.title = s2.interview_snapshot->>'title'" in code
    assert code.index("i.owner_id = s2.user_id") < code.index("i.owner_id is null")  # own first
    for word in ("delete", "drop", "alter", "insert"):
        assert word not in code


# ---- legacy reports and the history input -------------------------------------------------------


V1_REPORT = {  # analyze-v1, 24 Oct: improvements are text and how_to_fix only
    "overall_score": 2.6,
    "criteria": {"old_depth": 2.0, "structure": 3.0},
    "analysis": {"summary": "s", "improvements": [{"text": "Be specific", "how_to_fix": "h"}]},
}
OLD_ROW = {
    "id": "e8ec33ff",
    "interview_id": 1,
    "ended_at": "2026-10-24T10:00:00+00:00",
    "interview_snapshot": {"title": "General interview"},
    "rubric_snapshot": {"criteria": [{"id": "old_depth", "name": "Depth (old)"}]},
}


def test_legacy_v1_report_loads_into_the_history() -> None:
    e = previous_attempt(OLD_ROW, V1_REPORT)
    assert e["title"] == "General interview" and e["overall_score"] == 2.6
    assert e["improvement_items"] == [{"id": "e8ec33ff:0", "text": "Be specific", "status": "new"}]
    assert e["interview_summary"] == "" and e["analysis"]["summary"] == "s"
    assert e["criterion_names"] == {"old_depth": "Depth (old)"}
    # criterion ids the current rubric does not have give null deltas, not errors
    d = compute_deltas(3.0, {"relevance": 3.0, "structure": 3.5}, [e])
    assert d["criteria"]["relevance"] == {"vs_previous": None, "vs_first": None}
    assert d["criteria"]["structure"]["vs_previous"] == 0.5
    other = prompt_other_sessions([e])[0]
    assert other["criteria_averages"] == {"Depth (old)": 2.0, "structure": 3.0}  # by name
    assert previous_attempt({"id": "x"}, None)["improvement_items"] == []
    assert stored_improvements("s", {"improvements": [{"text": " "}, "junk", {"text": "A"}]}) == [
        {"id": "s:2", "text": "A", "continues": None, "status": "new"}
    ]


def _entry(sid: str, day: int, title: str, texts: list[str]) -> dict[str, Any]:
    return {
        "session_id": sid,
        "title": title,
        "ended_at": f"2026-10-{day:02d}T10:00:00+00:00",
        "overall_score": 3.0,
        "criteria": {},
        "criterion_names": {},
        "improvements": texts,
        "improvement_items": [{"id": f"{sid}:{i}", "text": t} for i, t in enumerate(texts)],
    }


def test_other_sessions_are_capped_newest_first_and_improvements_carry_ids() -> None:
    others = [_entry(f"o{d}", d, "Backend", [f"fix {d}"]) for d in (20, 19, 18, 17, 16, 15)]
    out = prompt_other_sessions(others)
    assert [o["date"] for o in out] == [f"2026-10-{d}" for d in (20, 19, 18, 17, 16)]
    same = [_entry("s1", 10, "General", ["be specific"]), _entry("s2", 12, "General", ["quantify"])]
    imps = prompt_previous_improvements(same, others)
    assert [i["id"] for i in imps][:3] == ["o20:0", "o19:0", "o18:0"]  # newest first
    assert {i["id"] for i in imps} >= {"s1:0", "s2:0"} and "o15:0" not in {i["id"] for i in imps}
    assert imps[0] == {
        "id": "o20:0",
        "text": "fix 20",
        "date": "2026-10-20",
        "interview": "Backend",
    }


def test_history_loader_keeps_same_interview_and_other_recent_sessions() -> None:
    from app.routes.call import _history

    store = Db(FakeSupabase())

    async def seed() -> str:
        async def done(interview_id: int, title: str, score: float) -> str:
            s = await store.insert_session(
                "u1",
                interview_id,
                {"title": title, "questions": []},
                {"title": "r", "criteria": []},
            )
            await store.set_status(s["id"], "COMPLETE", ended=True)
            await store.insert_report(
                Report(
                    interview_id=s["id"],
                    overall_score=score,
                    criteria={},
                    questions=[],
                    analysis=AnalysisOutput(summary="s"),
                    prompt_version="analyze-v4",
                )
            )
            return str(s["id"])

        for i in range(4):
            await done(1, "General", 2.0 + i / 10)  # same interview: four attempts
        for i in range(7):
            await done(2 + i, f"Other {i}", 3.0)  # seven other interviews
        aborted = await store.insert_session("u1", 9, {"title": "x", "questions": []}, {})
        await store.set_status(aborted["id"], "ABORTED", ended=True)
        current = await store.insert_session("u1", 1, {"title": "General", "questions": []}, {})
        return str(current["id"])

    current = asyncio.run(seed())
    same, earlier = asyncio.run(_history(store, "u1", 1, current))
    assert [e["overall_score"] for e in same] == [2.0, 2.1, 2.2, 2.3]  # all, oldest first
    # AMI-45: every earlier completed session, any interview, newest first (not the current one,
    # not the aborted one)
    assert len(earlier) == 11 and current not in {e["session_id"] for e in earlier}
    assert [e["title"] for e in earlier][:3] == ["Other 6", "Other 5", "Other 4"]
    assert [e["overall_score"] for e in earlier][-4:] == [2.3, 2.2, 2.1, 2.0]
    none_same, all_earlier = asyncio.run(_history(store, "u1", None, current))
    assert none_same == [] and len(all_earlier) == 11


# ---- analyze-v5 in the Brain -------------------------------------------------------------------


def _brain(previous: list[dict], earlier: list[dict]) -> Brain:
    snap = build_snapshot(
        {"title": "General", "interviewer_persona": "Maya.", "tags": []},
        [{"id": 1, "question": "Tell me about a migration.", "key_points": ["k"], "tags": []}],
    )
    return Brain(
        bank_from_snapshot(snap, opening="Hi. Tell me about a migration.", closing="Thanks."),
        load_rubric(SAMPLES / "rubric.json"),
        candidate_first_name="Sam",
        feedback_stage=True,
        previous_attempts=previous,
        earlier_sessions=earlier,
    )


async def test_analyze_v5_input_ids_continues_and_status(
    caplog: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANALYZE_PROMPT", "v5")  # AMI-44's input; v6 is in test_report_tracking.py
    get_settings.cache_clear()
    previous = [_entry("s1", 10, "General", ["Be specific"])]
    others = [_entry("o1", 20, "Backend", ["Quantify results"])]
    b = _brain(previous, [*others, *previous])  # v5 derives "others": earlier minus the last 3
    await b.next_line(b"")
    await b.next_line(PCM, transcript_words=6, timing=timing("We moved to the cloud."))
    assert b.state == State.ANALYZING
    fake.push(
        AnalysisV5Output(
            summary="s",
            improvements=[
                ImprovementV5(
                    text="Quantify results", how_to_fix="h", continues="o1:0", status="new"
                ),  # continues: status becomes "repeated"
                ImprovementV5(
                    text="Lead with the headline",
                    how_to_fix="h",
                    continues="nope:9",
                    status="improving",
                ),  # unknown id: dropped
            ],
            progress=ProgressOutputV5(
                summary="p",
                addressed_previous_improvements=[
                    AddressedImprovementV5(id="s1:0", addressed="yes", evidence="e"),
                    AddressedImprovementV5(id="ghost", addressed="no"),
                ],
            ),
        )
    )
    with caplog.at_level(logging.INFO, logger="app.brain"):
        await b.prepare_feedback("sess9")
    report = b.report_ready
    assert report is not None and report.prompt_version == "analyze-v5"
    a, c = report.analysis.improvements
    assert (a.id, a.continues, a.status) == ("sess9:0", "o1:0", "repeated")
    assert (c.id, c.continues, c.status) == ("sess9:1", None, "new")
    judged = report.analysis.progress.addressed_previous_improvements
    assert [(j.id, j.text, j.addressed) for j in judged] == [("s1:0", "Be specific", "yes")]
    assert report.progress is not None  # other sessions count as history
    call = [x for x in fake.calls if x["schema"] == "AnalysisV5Output"][-1]
    payload = json.loads(call["parts"][0].split("\n", 1)[1])
    assert payload["other_sessions"][0]["interview"] == "Backend"
    assert [p["id"] for p in payload["previous_improvements"]] == ["o1:0", "s1:0"]
    assert call["system"].startswith("# Who you are\nMaya.") and '"continues"' in call["system"]
    line = next(r.message for r in caplog.records if r.message.startswith("history "))
    assert "version=v5 same_interview=1 other_interviews=1 previous_improvements=2" in line
    assert "continued=1" in line


def test_v5_prompt_rules() -> None:
    t = p_analyze.TASK_V5
    assert '"other_sessions"' in t and '"previous_improvements"' in t and '"continues"' in t
    assert "this came up in your" in t and 'one entry per item in "previous_improvements"' in t
    assert 'and "new" when "continues" is ""' in t
    assert "one entry per improvement suggested in the most recent" not in t  # the v4 rule went


# ---- threads ------------------------------------------------------------------------------------


def _session(
    sid: str,
    day: int,
    improvements: list[dict],
    judged: list[dict] | None = None,
    title: str = "General",
) -> dict[str, Any]:
    return {
        "session_id": sid,
        "ended_at": f"2026-10-{day:02d}T10:00:00+00:00",
        "interview_id": 1,
        "title": title,
        "analysis": {
            "improvements": improvements,
            "progress": {"addressed_previous_improvements": judged or []},
        },
    }


def test_threads_continue_resolve_improve_and_start_new() -> None:
    sessions = [
        _session(
            "a",
            20,
            [
                {"text": "Be specific", "how_to_fix": "h"},  # v1 shape, no ids
                {"text": "Fewer fillers", "how_to_fix": "h"},
            ],
        ),
        _session(
            "b",
            22,
            [{"id": "b:0", "text": "Be more specific", "continues": "a:0", "status": "repeated"}],
            judged=[{"id": "a:1", "text": "Fewer fillers", "addressed": "yes"}],
            title="Backend",
        ),
        _session(
            "c",
            24,
            [{"id": "c:0", "text": "Name your own part", "continues": None}],
            judged=[{"text": "Be more specific", "addressed": "partly"}],
        ),  # by text (v4)
    ]
    threads = build_threads(sessions)
    by_area = {t["area"]: t for t in threads}
    spec = by_area["Be more specific"]
    assert spec["status"] == "improving" and spec["id"] == "a:0"
    assert [s["session_id"] for s in spec["sessions"]] == ["a", "b"]
    assert spec["first_seen"].startswith("2026-10-20") and spec["last_seen"].startswith(
        "2026-10-22"
    )
    assert spec["sessions"][1]["title"] == "Backend" and spec["sessions"][1]["status"] == "repeated"
    assert by_area["Fewer fillers"]["status"] == "resolved"  # judged yes, not continued
    assert by_area["Name your own part"]["status"] == "open"  # new, nothing later
    assert [t["status"] for t in threads] == ["open", "improving", "resolved"]


def test_a_continued_improvement_is_not_resolved_by_an_old_judgement() -> None:
    sessions = [
        _session("a", 20, [{"text": "Be specific"}]),
        _session(
            "b",
            21,
            [{"id": "b:0", "text": "Be specific", "continues": "a:0"}],
            judged=[{"id": "a:0", "text": "Be specific", "addressed": "yes"}],
        ),
    ]
    [thread] = build_threads(sessions)
    assert thread["status"] == "open" and len(thread["sessions"]) == 2


# ---- GET /me/progress and older reports --------------------------------------------------------


def test_me_progress_timeline_and_threads(client: TestClient, db: Db) -> None:  # noqa: F811
    async def seed() -> list[str]:
        ids = []
        reports = [
            ("General interview", V1_REPORT["analysis"], "analyze-v1", 2.6),
            (
                "General interview",
                {
                    "summary": "s",
                    "improvements": [
                        {
                            "id": "X:0",
                            "text": "Be more specific",
                            "how_to_fix": "h",
                            "continues": None,
                        }
                    ],
                },
                "analyze-v4",
                2.3,
            ),
        ]
        for title, analysis, version, score in reports:
            s = await db.insert_session(
                "user-1",
                1,
                {"title": title, "questions": []},
                {"criteria": [{"id": "structure", "name": "Structure"}]},
            )
            await db.set_status(s["id"], "COMPLETE", ended=True)
            db.c.tables.setdefault("reports", []).append(
                {
                    "session_id": s["id"],
                    "overall_score": score,
                    "criteria": {"structure": score},
                    "analysis": analysis,
                    "prompt_version": version,
                }
            )
            ids.append(str(s["id"]))
        other = await db.insert_session("user-2", 1, {"title": "t", "questions": []}, {})
        await db.set_status(other["id"], "COMPLETE", ended=True)
        return ids

    ids = asyncio.run(seed())
    body = client.get("/api/me/progress", headers=bearer()).json()
    assert [t["session_id"] for t in body["timeline"]] == ids  # oldest first, the caller's only
    first = body["timeline"][0]
    assert first["title"] == "General interview" and first["overall_score"] == 2.6
    assert first["criteria"] == [{"id": "structure", "name": "Structure", "score": 2.6}]
    assert {t["area"] for t in body["threads"]} == {"Be specific", "Be more specific"}
    assert all(t["status"] == "open" for t in body["threads"])
    assert set(body["threads"][0]) == {
        "id",
        "area",
        "status",
        "first_seen",
        "last_seen",
        "sessions",
    }
    assert client.get("/api/me/progress", headers=bearer("nobody")).json() == {
        "timeline": [],
        "threads": [],
    }


def test_v3_and_v4_reports_load_with_derived_ids(client: TestClient, db: Db) -> None:  # noqa: F811
    for version, improvement in (
        ("analyze-v3", {"text": "Be concrete", "how_to_fix": "h"}),
        (
            "analyze-v4",
            Improvement(text="Lead with it", how_to_fix="h", why="w", steps=["a"]).model_dump(
                exclude={"id", "continues"}
            ),
        ),
    ):
        s = asyncio.run(db.insert_session("user-1", 1, {"title": "T", "questions": []}, {}))
        db.c.tables.setdefault("reports", []).append(
            {
                "session_id": s["id"],
                "overall_score": 3.0,
                "criteria": {},
                "analysis": {"summary": "s", "improvements": [improvement]},
                "prompt_version": version,
            }
        )
        body = client.get(f"/api/sessions/{s['id']}/report", headers=bearer()).json()
        imp = body["analysis"]["improvements"][0]
        assert imp["id"] == f"{s['id']}:0" and imp["continues"] is None
        assert body["prompt_version"] == version
