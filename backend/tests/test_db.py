"""app.db against the fake Supabase (AMI-37 data model v3): visibility (own + starter), owner-only
writes, foreign-key behaviour, sessions, session questions and reports."""

from typing import Any

import pytest

import app.db as dbmod
from app.config import get_settings
from app.db import Db, DbNotConfigured, is_fk_violation, like_escape
from app.models import AnalysisOutput, CriterionScore, GradeOutput, QuestionResult, Report
from tests.fakes.supabase import FakeSupabase
from tests.v3_seed import RUBRIC, seed_starters, snapshot


@pytest.fixture
def db() -> Db:
    return Db(FakeSupabase())


def q(text: str, tags: list[str] | None = None) -> dict[str, Any]:
    return {"question": text, "key_points": ["k"], "tags": tags or []}


async def test_rubrics_own_and_starter(db: Db) -> None:
    starter = seed_starters(db)["rubric_id"]
    mine = await db.insert_rubric("u1", RUBRIC)
    listed = await db.list_rubrics("u1")
    assert [(r["id"], r["shared"]) for r in listed] == [(mine["id"], False), (starter, True)]
    assert [r["id"] for r in await db.list_rubrics("u2")] == [starter]
    assert await db.update_rubric(starter, "u1", RUBRIC) is None  # never the starter
    assert (await db.update_rubric(mine["id"], "u1", {**RUBRIC, "title": "R2"}))["data"]["title"]
    assert await db.delete_rubric(mine["id"], "u2") is False
    assert await db.rubric_titles([starter, mine["id"]]) == {
        starter: "General interview",
        mine["id"]: "R2",
    }


async def test_questions_visibility_filters_and_paging(db: Db) -> None:
    starter = seed_starters(db)["question_ids"]
    a, b = await db.insert_questions(
        "u1", [q("Design a 100% uptime cache", ["system design"]), q("Lead a team", ["leadership"])]
    )
    await db.insert_questions("u2", [q("Not yours")])
    rows = await db.list_questions("u1")
    assert {r["id"] for r in rows} == {a["id"], b["id"], *starter}
    assert {r["id"]: r["shared"] for r in rows}[starter[0]] is True and "owner_id" not in rows[0]
    assert [r["id"] for r in await db.list_questions("u1", tag="leadership")] == [b["id"]]
    assert [r["id"] for r in await db.list_questions("u1", q="100%")] == [a["id"]]
    assert [r["id"] for r in await db.list_questions("u1", q="mistake")] == [starter[2]]
    assert len(await db.list_questions("u1", limit=2)) == 2
    assert await db.get_question(a["id"], "u2") is None
    assert (await db.get_question(starter[0], "u2"))["owner_id"] is None
    assert set(await db.visible_questions([a["id"], starter[0], 999], "u1")) == {
        a["id"],
        starter[0],
    }
    assert await db.update_question(starter[0], "u1", {"question": "x"}) is None
    assert (await db.update_question(a["id"], "u1", {"tags": ["cache"]}))["tags"] == ["cache"]
    assert like_escape("50%_off*") == "50\\%\\_off"


async def test_interview_items_order_update_and_foreign_keys(db: Db) -> None:
    s = seed_starters(db)
    [mine] = await db.insert_questions("u1", [q("Mine?")])
    row = await db.insert_interview(
        "u1",
        {"title": "T", "rubric_id": s["rubric_id"], "tags": []},
        [mine["id"], s["question_ids"][0]],
    )
    iid = row["id"]
    assert (await db.interview_items([iid]))[iid] == [mine["id"], s["question_ids"][0]]
    assert await db.interviews_using_question(mine["id"]) == [iid]
    with pytest.raises(Exception) as e:  # in use: the schema refuses the delete
        await db.delete_question(mine["id"], "u1")
    assert is_fk_violation(e.value)
    updated = await db.update_interview(
        iid, "u1", {"title": "T2"}, [s["question_ids"][1], mine["id"]]
    )
    assert updated["title"] == "T2"
    assert (await db.interview_items([iid]))[iid] == [s["question_ids"][1], mine["id"]]
    assert await db.interviews_using_rubric(s["rubric_id"]) == sorted([s["interview_id"], iid])
    session = await db.insert_session("u1", iid, snapshot(), RUBRIC)
    assert await db.delete_interview(iid, "u2") is False
    assert await db.delete_interview(iid, "u1") is True
    assert (await db.interview_items([iid])) == {}  # items cascade
    kept = await db.get_session(session["id"])
    assert kept["interview_id"] is None and kept["interview_snapshot"]["title"] == "T"  # set null
    assert await db.delete_question(mine["id"], "u1") is True  # no longer in use


async def test_sessions_counts_progress_and_paging(db: Db) -> None:
    iid = seed_starters(db)["interview_id"]
    ids = []
    for status in ("COMPLETE", "ABORTED", "COMPLETE"):
        row = await db.insert_session("u1", iid, snapshot(), RUBRIC, opening="Hi.", closing="Bye.")
        await db.set_status(row["id"], status, ended=True)
        ids.append(row["id"])
    await db.insert_session("u2", iid, snapshot(), RUBRIC)
    row = await db.get_session(ids[0])
    assert row["status"] == "COMPLETE" and row["ended_at"] and row["opening"] == "Hi."
    assert await db.session_counts("u1", [iid, 999]) == {iid: 3}
    assert [s["id"] for s in await db.completed_sessions("u1", iid)] == [ids[0], ids[2]]
    listed = await db.list_sessions("u1", interview_id=iid)
    assert [s["id"] for s in listed] == ids[::-1]
    older = await db.list_sessions("u1", before=listed[0]["started_at"])
    assert ids[2] not in [s["id"] for s in older]
    assert len(await db.list_sessions("u1", limit=2)) == 2


def _result() -> QuestionResult:
    return QuestionResult(
        position=1,
        question_id="1",
        asked_text="Q?",
        result=GradeOutput(transcript="t", criteria=[CriterionScore(id="depth", score=3)]),
        score=3.0,
        status="graded",
    )


async def test_session_questions_and_report(db: Db) -> None:
    s = await db.insert_session("u1", None, snapshot(), RUBRIC)
    await db.upsert_question(s["id"], _result())
    await db.upsert_question(s["id"], _result())  # idempotent per position
    qs = await db.list_session_questions(s["id"])
    assert len(qs) == 1 and qs[0]["session_id"] == s["id"]
    rep = Report(
        interview_id=s["id"],
        overall_score=3.0,
        criteria={"depth": 3.0},
        questions=[_result()],
        analysis=AnalysisOutput(summary="s"),
        prompt_version="analyze-v2.1",
    )
    assert rep.session_id == s["id"]
    await db.insert_report(rep)
    got = await db.get_report(s["id"])
    assert got["overall_score"] == 3.0 and got["analysis"]["summary"] == "s"
    assert await db.overall_scores([s["id"], "nope"]) == {s["id"]: 3.0}


async def test_get_db_requires_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SUPABASE_URL", "")
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "")
    monkeypatch.setenv("SUPABASE_SECRET_KEY", "")
    get_settings.cache_clear()
    dbmod.reset()
    with pytest.raises(DbNotConfigured):
        await dbmod.get_db()
    get_settings.cache_clear()
