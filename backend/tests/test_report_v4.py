"""AMI-43: report data for the redesigned report page. analyze-v4 (richer improvements, notes per
criterion and question; quotes checked against the transcripts), the delivery bands and
practise_next computed in code, `used_in` on questions, `best_score` on interviews, and v3
reports still loading. Fake LM and fake Supabase only."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.brain import Brain, State
from app.config import get_settings
from app.db import Db
from app.delivery import delivery_summary
from app.interview_model import bank_from_snapshot, build_snapshot
from app.lm.prompts import analyze as p_analyze
from app.models import (
    AnalysisOutput,
    AnalysisV4Output,
    CriterionNote,
    DeliveryMetrics,
    ImprovementV4,
    QuestionNote,
    Report,
    load_rubric,
    verbatim_quote,
)
from app.practise import practise_next
from tests.fakes import lm as fake
from tests.test_api import bearer, client, db  # noqa: F401  (fixtures)
from tests.test_stages import PCM, timing
from tests.v3_seed import seed_profile, seed_starters

SAMPLES = Path(__file__).resolve().parents[1] / "samples"


@pytest.fixture(autouse=True)
def _reset(monkeypatch: pytest.MonkeyPatch) -> Any:
    for key in ("FLOW_PROMPT", "CHECK_PROMPT"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("ANALYZE_PROMPT", "v4")  # AMI-43's tests; analyze-v5 is in test_tracks.py
    get_settings.cache_clear()
    fake.reset()
    yield
    fake.reset()
    get_settings.cache_clear()


# ---- quotes and the v4 conversion -----------------------------------------------------------


@pytest.mark.parametrize(
    ("quote", "kept"),
    [
        ("it was just me on that product", "it was just me on that product"),
        ("“It was JUST me   on that product”", "It was JUST me   on that product"),
        ("So, basically, I don’t know…", "So, basically, I don’t know"),
        ("it was only me on that product", ""),  # not said: dropped
        ("", ""),
    ],
)
def test_quote_is_kept_only_when_a_transcript_contains_it(quote: str, kept: str) -> None:
    transcripts = ["Basically, it was just me on that product.", "So, basically, I don't know how."]
    assert verbatim_quote(quote, transcripts) == kept


def _v4(**over: Any) -> AnalysisV4Output:
    imp = ImprovementV4(
        text="Finish with a result",
        how_to_fix="Close with one number.",
        question_ids=["1", "99"],
        why="Impact stays unclear.",
        quote="not in any transcript",
        steps=["a", " ", "b", "c", "d"],
        stronger_version="We moved [number] customers.",
        status="repeated",
    )
    return AnalysisV4Output(
        summary="s",
        improvements=[imp, imp, imp, imp],
        criterion_notes=[
            CriterionNote(criterion_id="depth", note="Good."),
            CriterionNote(criterion_id="nope", note="x"),
        ],
        question_notes=[
            QuestionNote(question_id="1", note="Clear."),
            QuestionNote(question_id="7", note="x"),
        ],
        **over,
    )


def test_v4_output_becomes_the_stored_analysis() -> None:
    a = _v4().to_analysis(
        transcripts=["fake"], criterion_ids=["depth"], question_ids=["1"], has_previous=False
    )
    assert len(a.improvements) == 3
    first = a.improvements[0]
    assert first.question_ids == ["1"] and first.steps == ["a", "b", "c"] and first.quote == ""
    assert first.status == "new"  # no earlier attempt
    assert first.why == "Impact stays unclear." and first.stronger_version.startswith("We moved")
    assert a.criterion_notes == {"depth": "Good."} and a.question_notes == {"1": "Clear."}
    again = _v4().to_analysis(transcripts=[], criterion_ids=[], question_ids=[], has_previous=True)
    assert again.improvements[0].status == "repeated"
    stored = Report(
        interview_id="s",
        overall_score=None,
        criteria={},
        questions=[],
        analysis=a,
        prompt_version="analyze-v4",
    ).model_dump(mode="json")
    assert stored["analysis"]["improvements"][0]["steps"] == ["a", "b", "c"]
    assert stored["analysis"]["criterion_notes"] == {"depth": "Good."}


def test_analyze_v4_prompt_adds_the_report_details() -> None:
    sys = p_analyze.system_v4("Maya.")
    assert sys.startswith("# Who you are\nMaya.\n") and p_analyze.TASK_V3.strip()[:60] in sys
    for part in (
        '"why"',
        '"quote"',
        "copied exactly from a",
        '"steps": one to three',
        '"stronger_version"',
        "Never invent facts",
        '"status": "repeated"',
        '"criterion_notes"',
        '"question_notes"',
        'always\n  "new" without',
    ):
        assert part in sys, part


async def test_brain_runs_analyze_v4_with_the_fixture() -> None:
    snap = build_snapshot(
        {"title": "T", "interviewer_persona": "Maya.", "tags": []},
        [{"id": 1, "question": "Tell me about a migration.", "key_points": ["k"], "tags": []}],
    )
    brain = Brain(
        bank_from_snapshot(snap, opening="Hi. Tell me about a migration.", closing="Thanks."),
        load_rubric(SAMPLES / "rubric.json"),  # depth / tradeoffs / clarity, as the fake grader
        candidate_first_name="Sam",
        feedback_stage=True,
    )
    await brain.next_line(b"")
    await brain.next_line(PCM, transcript_words=6, timing=timing("We moved to the cloud."))
    assert brain.state == State.ANALYZING
    await brain.prepare_feedback("s1")
    report = brain.report_ready
    assert report is not None and report.prompt_version == "analyze-v4"
    imp = report.analysis.improvements[0]
    assert imp.quote == "fake transcript"  # the fake grader's transcript contains it: kept
    assert imp.status == "new" and len(imp.steps) == 3  # first attempt: "new"
    assert report.analysis.criterion_notes == {"depth": "Fake criterion note."}
    assert report.analysis.question_notes == {"1": "Fake question note."}
    assert report.delivery_summary is not None and "words_per_minute" in report.delivery_summary
    call = [c for c in fake.calls if c["schema"] == "AnalysisV4Output"][-1]
    payload = json.loads(call["parts"][0].split("\n", 1)[1])
    assert {"id": "depth", "name": "Technical depth"} in payload["criteria"]


# ---- delivery bands -------------------------------------------------------------------------


def _q(
    words: int,
    seconds: float,
    *,
    wpm: float = 0,
    fillers: float = 0,
    first: float | None = None,
    followups: int = 0,
) -> dict[str, Any]:
    return {
        "metrics": DeliveryMetrics(
            words=words,
            answer_seconds=seconds,
            words_per_minute=wpm,
            fillers_per_100_words=fillers,
            time_to_first_word_s=first,
            followups_needed=followups,
        ).model_dump()
    }


@pytest.mark.parametrize(
    ("words", "seconds", "band"),
    [(130, 60, "good"), (160, 60, "good"), (129, 60, "watch"), (161, 60, "watch")],
)
def test_pace_band(words: int, seconds: float, band: str) -> None:
    d = delivery_summary([_q(words, seconds)])["words_per_minute"]
    assert d["band"] == band and (d["good_min"], d["good_max"]) == (130, 160)


def test_bands_and_weighted_averages() -> None:
    qs = [
        _q(100, 40, fillers=2.0, first=1.0, followups=1),
        _q(300, 120, fillers=4.0, first=2.0),
        _q(0, 0, first=None, followups=1),  # unanswered: not in pace, fillers or length
    ]
    d = delivery_summary(qs)
    assert d["words_per_minute"]["value"] == 150.0  # 400 words in 160 s
    assert d["fillers_per_100_words"] == {
        "value": 3.5,
        "band": "watch",
        "good_min": None,
        "good_max": 3.0,
    }
    assert (
        d["average_answer_seconds"]["value"] == 80.0
        and d["average_answer_seconds"]["band"] == "good"
    )
    assert d["time_to_first_word_s"]["value"] == 1.5 and d["time_to_first_word_s"]["band"] == "good"
    assert d["followups_needed"] == {"value": 2, "of": 3, "band": "watch"}  # more than half
    edge = delivery_summary([_q(100, 44.9, fillers=2.99, first=3.0), _q(100, 90, first=3.0)])
    assert edge["fillers_per_100_words"]["band"] == "good"
    assert edge["time_to_first_word_s"]["band"] == "good"  # up to 3 inclusive
    assert delivery_summary([_q(100, 44, first=3.1)])["average_answer_seconds"]["band"] == "watch"
    assert delivery_summary([_q(100, 44, first=3.1)])["time_to_first_word_s"]["band"] == "watch"
    half = delivery_summary([_q(10, 10, followups=1), _q(10, 10)])["followups_needed"]
    assert half == {"value": 1, "of": 2, "band": "good"}  # exactly half is fine
    empty = delivery_summary([])
    assert empty["words_per_minute"] == {
        "value": None,
        "band": None,
        "good_min": 130.0,
        "good_max": 160.0,
    }
    assert empty["followups_needed"] == {"value": 0, "of": 0, "band": None}


# ---- practise_next ----------------------------------------------------------------------------


def _lib(qid: int, text: str, tags: list[str], day: int) -> dict[str, Any]:
    return {"id": qid, "question": text, "tags": tags, "created_at": f"2026-10-{day:02d}"}


def test_practise_next_ranking_and_exclusions() -> None:
    asked = [
        {"id": "1", "question": "Tell me about a conflict.", "tags": ["teamwork", "conflict"]},
        {"id": "2", "question": "Describe a measurable win.", "tags": ["results"]},
        {"id": "3", "question": "Why this role?", "tags": ["motivation"]},
    ]
    graded = [
        {"question_id": "1", "score": 2.0},
        {"question_id": "2", "score": 4.0},
        {"question_id": "3", "score": 2.5},
    ]
    improvements = [{"question_ids": ["2"]}, {"question_ids": ["1"]}]
    library = [
        _lib(1, "Tell me about a conflict.", ["teamwork"], 1),  # asked (id): excluded
        _lib(50, "  tell me about a CONFLICT. ", ["teamwork"], 2),  # asked (same text): excluded
        _lib(10, "Persuade someone who disagreed.", ["teamwork", "conflict"], 3),  # 2 tags → area 1
        _lib(11, "A project with measurable impact.", ["results"], 4),  # 1 tag → area 0
        _lib(12, "A stakeholder pushed back.", ["conflict"], 5),  # 1 tag → area 1
        _lib(13, "What motivates you?", ["motivation"], 6),  # no area; a weak question's tag
        _lib(14, "Unrelated.", ["sql"], 7),
    ]
    out = practise_next(library, asked, graded, improvements)
    assert [s["question_id"] for s in out] == [10, 12, 11]  # overlap 2, then 1 (newest first)
    assert [s["targets"] for s in out] == [1, 1, 0]
    assert out[0] == {
        "question_id": 10,
        "text": "Persuade someone who disagreed.",
        "tags": ["teamwork", "conflict"],
        "targets": 1,
    }
    # without improvements, the lowest-scoring questions' tags decide; targets stay null
    weak = practise_next(library, asked, graded, [])
    assert weak[0]["question_id"] in (10, 12, 13) and all(s["targets"] is None for s in weak)
    assert {s["question_id"] for s in weak[:3]} == {10, 12, 13}  # tags of questions 1 and 3
    assert practise_next([library[0], library[1]], asked, graded, improvements) == []


# ---- API: used_in, best_score, the report ------------------------------------------------------


def test_questions_used_in_counts_the_callers_own_interviews(client: TestClient, db: Db) -> None:  # noqa: F811
    s = seed_starters(db)
    h = bearer()
    mine = client.post("/api/questions", json={"question": "Mine?"}, headers=h).json()["id"]
    body = {"title": "A", "question_ids": [mine, s["question_ids"][0]], "rubric_id": s["rubric_id"]}
    client.post("/api/interviews", json=body, headers=h)
    client.post("/api/interviews", json={**body, "title": "B", "question_ids": [mine]}, headers=h)
    other = {**body, "question_ids": [s["question_ids"][0]]}
    client.post("/api/interviews", json=other, headers=bearer("user-2"))  # not the caller's
    used = {q["id"]: q["used_in"] for q in client.get("/api/questions", headers=h).json()}
    assert used[mine] == 2
    assert used[s["question_ids"][0]] == 1  # the starter interview and user-2's are not counted
    assert used[s["question_ids"][3]] == 0


def _finish(
    store: Db, sid: str, score: float | None, status: str = "COMPLETE", **analysis: Any
) -> None:
    async def run() -> None:
        await store.set_status(sid, status, ended=True)
        if score is not None:
            await store.insert_report(
                Report(
                    interview_id=sid,
                    overall_score=score,
                    criteria={"structure": score},
                    questions=[],
                    analysis=AnalysisOutput(summary="s", **analysis),
                    prompt_version="analyze-v3",
                )
            )

    asyncio.run(run())


def test_interviews_carry_attempts_and_best_score(client: TestClient, db: Db) -> None:  # noqa: F811
    s = seed_starters(db)
    seed_profile(db, "user-1")
    h = bearer()
    iid = s["interview_id"]
    sids = [
        client.post("/api/sessions", json={"interview_id": iid}, headers=h).json()["id"]
        for _ in range(3)
    ]
    _finish(db, sids[0], 2.5)
    _finish(db, sids[1], 3.5)
    _finish(db, sids[2], 4.5, status="ABORTED")  # not completed: not a best score
    row = next(r for r in client.get("/api/interviews", headers=h).json() if r["id"] == iid)
    assert row["attempts"] == 3 and row["best_score"] == 3.5
    mine = client.post(
        "/api/interviews",
        json={"title": "M", "question_ids": s["question_ids"][:1], "rubric_id": s["rubric_id"]},
        headers=h,
    ).json()
    assert mine["best_score"] is None and mine["attempts"] == 0


def test_a_v3_report_still_loads_with_defaults_and_computed_extras(
    client: TestClient,  # noqa: F811
    db: Db,  # noqa: F811
) -> None:
    s = seed_starters(db)
    seed_profile(db, "user-1")
    h = bearer()
    sid = client.post("/api/sessions", json={"interview_id": s["interview_id"]}, headers=h).json()[
        "id"
    ]
    # a report as analyze-v3 stored it: improvements without why/quote/steps/...
    v3_analysis = {
        "summary": "s",
        "improvements": [
            {"text": "Be concrete", "how_to_fix": "h", "question_ids": [str(s["question_ids"][1])]}
        ],
    }
    db.c.tables.setdefault("reports", []).append(
        {
            "session_id": sid,
            "overall_score": 3.0,
            "criteria": {"structure": 3.0},
            "analysis": v3_analysis,
            "prompt_version": "analyze-v3",
        }
    )
    asyncio.run(db.set_status(sid, "COMPLETE", ended=True))
    own = client.post(
        "/api/questions",
        json={"question": "Handle a conflict?", "tags": ["behavioural"]},
        headers=h,
    ).json()
    body = client.get(f"/api/sessions/{sid}/report", headers=h).json()
    imp = body["analysis"]["improvements"][0]
    assert imp["text"] == "Be concrete" and imp["why"] == "" and imp["steps"] == []
    assert imp["status"] == "new" and imp["quote"] == ""
    assert body["analysis"]["criterion_notes"] == {} and body["analysis"]["question_notes"] == {}
    assert body["prompt_version"] == "analyze-v3"
    assert body["delivery_summary"]["followups_needed"] == {"value": 0, "of": 0, "band": None}
    # the four starter questions were asked; the user's own tagged question is suggested,
    # aimed at improvement 0 (its question is tagged behavioural)
    assert body["practise_next"] == [
        {
            "question_id": own["id"],
            "text": "Handle a conflict?",
            "tags": ["behavioural"],
            "targets": 0,
        }
    ]


async def test_analyze_replay_refuses_without_the_owner_flag(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from scripts.analyze_replay import REFUSAL, main

    assert await main(["nope.report.json"]) == 1
    assert f"{REFUSAL}: set ALLOW_REAL_MODEL_CALLS=1 (owner only)" in capsys.readouterr().err
    assert fake.calls == []
