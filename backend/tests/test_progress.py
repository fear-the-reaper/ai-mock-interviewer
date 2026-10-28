"""AMI-41 (docs/wave10-product.md §5): analyze-v3 writes a neutral interview summary and, when the
candidate has completed this interview before, the progress text; the backend computes the deltas
and stores all three on the report. Fake LM and fake Supabase only."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from app.brain import Brain, State
from app.config import get_settings
from app.db import Db
from app.interview_model import bank_from_snapshot, build_snapshot
from app.lm.prompts import analyze as p_analyze
from app.lm.prompts.persona import PRECEDENCE
from app.models import (
    AddressedImprovement,
    AnalysisOutput,
    Improvement,
    ProgressOutput,
    Report,
    load_rubric,
)
from app.progress import compute_deltas, previous_attempt, prompt_attempts
from tests.fakes import lm as fake
from tests.fakes.supabase import FakeSupabase
from tests.test_stages import PCM, timing

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
PERSONA = "Maya, a warm but direct hiring manager."


@pytest.fixture(autouse=True)
def _reset(monkeypatch: pytest.MonkeyPatch) -> Any:
    for key in ("FLOW_PROMPT", "CHECK_PROMPT"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("ANALYZE_PROMPT", "v3")  # AMI-41's tests; analyze-v4 is in test_report_v4.py
    get_settings.cache_clear()
    fake.reset()
    yield
    fake.reset()
    get_settings.cache_clear()


def attempt(day: int, overall: float, structure: float, improvements: list[str]) -> dict:
    return {
        "session_id": f"s{day}",
        "ended_at": f"2026-10-{day:02d}T10:00:00+00:00",
        "overall_score": overall,
        "criteria": {"structure": structure},
        "improvements": improvements,
    }


def test_deltas_vs_previous_and_first_with_nulls() -> None:
    none = compute_deltas(3.0, {"structure": 3.0, "relevance": 2.0}, [])
    assert none == {
        "overall": {"vs_previous": None, "vs_first": None},
        "criteria": {
            "structure": {"vs_previous": None, "vs_first": None},
            "relevance": {"vs_previous": None, "vs_first": None},
        },
    }
    prev = [attempt(1, 2.0, 1.5, []), attempt(5, 2.75, 2.5, [])]
    d = compute_deltas(3.25, {"structure": 3.0, "relevance": 2.0}, prev)
    assert d["overall"] == {"vs_previous": 0.5, "vs_first": 1.25}
    assert d["criteria"]["structure"] == {"vs_previous": 0.5, "vs_first": 1.5}
    assert d["criteria"]["relevance"] == {"vs_previous": None, "vs_first": None}  # not scored then
    assert compute_deltas(None, {}, prev)["overall"] == {"vs_previous": None, "vs_first": None}


def test_prompt_gets_the_last_three_attempts_oldest_first() -> None:
    prev = [attempt(d, 2.0 + d / 10, 2.0, [f"fix {d}"]) for d in (1, 2, 3, 4)]
    out = prompt_attempts(prev)
    assert [a["date"] for a in out] == ["2026-10-02", "2026-10-03", "2026-10-04"]
    assert out[-1] == {
        "date": "2026-10-04",
        "overall_score": 2.4,
        "criteria_averages": {"structure": 2.0},
        "improvements_suggested": ["fix 4"],
    }
    row = {"id": "s9", "ended_at": "2026-10-09T00:00:00Z"}
    report = {
        "overall_score": 3.0,
        "criteria": {"x": 3.0},
        "analysis": {"improvements": [{"text": "Be concrete", "how_to_fix": "h"}]},
    }
    assert previous_attempt(row, report)["improvements"] == ["Be concrete"]
    assert previous_attempt(row, None)["overall_score"] is None


def test_analyze_v3_prompt() -> None:
    sys = p_analyze.system_v3(PERSONA)
    assert sys.startswith(f"# Who you are\n{PERSONA}\n\n# Your task now\n")
    assert sys.rstrip().endswith(PRECEDENCE)
    for part in (
        '"interview_summary"',
        "80 to 150 words",
        '"progress"',
        '"addressed_previous_improvements"',
        "No numbers in any text",
        'If "previous_attempts" is present, add one sentence on their progress',
        'End with: "Your full report is on screen now."',
        '"answer_status": "not_addressed"',
        "The scores are final; do not recompute",
    ):
        assert part in sys, part
    assert "You are writing the written feedback" not in sys


def _brain(previous: list[dict] | None) -> Brain:
    snap = build_snapshot(
        {"title": "General", "interviewer_persona": PERSONA, "tags": []},
        [{"id": 1, "question": "Tell me about a challenge.", "key_points": ["k"], "tags": []}],
    )
    return Brain(
        bank_from_snapshot(snap, opening="Hi Sam. Tell me about a challenge.", closing="Thanks."),
        load_rubric(SAMPLES / "general-rubric.json"),
        candidate_first_name="Sam",
        feedback_stage=True,
        previous_attempts=previous,
    )


async def _to_feedback(b: Brain) -> None:
    await b.next_line(b"")
    await b.next_line(PCM, transcript_words=6, timing=timing("I fixed a deploy pipeline."))
    assert b.state == State.ANALYZING


async def test_report_with_earlier_attempts_has_summary_progress_and_deltas() -> None:
    prev = [attempt(1, 2.0, 1.0, ["Be specific"]), attempt(2, 2.5, 2.0, ["Quantify results"])]
    b = _brain(prev)
    await _to_feedback(b)
    fake.push(
        AnalysisOutput(
            summary="s",
            spoken_feedback="Sam, better than last time. Your full report is on screen now.",
            interview_summary="The candidate described fixing a deploy pipeline.",
            progress=ProgressOutput(
                summary="Clearer structure than before.",
                improved=["structure"],
                addressed_previous_improvements=[
                    AddressedImprovement(text="Quantify results", addressed="partly", evidence="e")
                ],
            ),
            improvements=[Improvement(text="t", how_to_fix="h")],
        )
    )
    await b.prepare_feedback("s3")
    report = b.report_ready
    assert report is not None and report.prompt_version == "analyze-v3"
    assert report.interview_summary == "The candidate described fixing a deploy pipeline."
    assert report.progress["summary"] == "Clearer structure than before."
    assert report.progress["addressed_previous_improvements"][0]["addressed"] == "partly"
    assert report.deltas["overall"]["vs_previous"] == round(report.overall_score - 2.5, 2)
    assert report.deltas["overall"]["vs_first"] == round(report.overall_score - 2.0, 2)
    call = [c for c in fake.calls if c["schema"] == "AnalysisOutput"][-1]
    assert call["system"].startswith(f"# Who you are\n{PERSONA}")
    payload = json.loads(call["parts"][0].split("\n", 1)[1])
    assert [a["date"] for a in payload["previous_attempts"]] == ["2026-10-01", "2026-10-02"]
    assert payload["previous_attempts"][-1]["improvements_suggested"] == ["Quantify results"]
    assert b.feedback_line.startswith("Your overall score is")
    assert b.feedback_line.endswith("better than last time. Your full report is on screen now.")


async def test_first_attempt_has_no_progress_and_null_deltas() -> None:
    b = _brain(None)
    await _to_feedback(b)
    fake.push(AnalysisOutput(summary="s", interview_summary="The candidate described X."))
    await b.prepare_feedback("s1")
    report = b.report_ready
    assert report.progress is None and report.interview_summary == "The candidate described X."
    assert report.deltas["overall"] == {"vs_previous": None, "vs_first": None}
    call = [c for c in fake.calls if c["schema"] == "AnalysisOutput"][-1]
    assert "previous_attempts" not in call["parts"][0]


async def test_report_columns_are_stored_and_returned() -> None:
    db = Db(FakeSupabase())
    s = await db.insert_session("u1", 1, {"title": "T", "questions": []}, {"title": "R"})
    deltas = compute_deltas(3.0, {"structure": 3.0}, [])
    rep = Report(
        interview_id=s["id"],
        overall_score=3.0,
        criteria={"structure": 3.0},
        questions=[],
        analysis=AnalysisOutput(summary="s"),
        prompt_version="analyze-v3",
        interview_summary="Summary.",
        progress={"summary": "p"},
        deltas=deltas,
    )
    await db.insert_report(rep)
    row = await db.get_report(s["id"])
    assert row["interview_summary"] == "Summary." and row["progress"] == {"summary": "p"}
    assert row["deltas"] == deltas
    old = Report(
        interview_id="x",
        overall_score=None,
        criteria={},
        questions=[],
        analysis=AnalysisOutput(summary="s"),
        prompt_version="analyze-v1",
    )
    await db.insert_report(old)
    assert "interview_summary" not in (await db.get_report("x"))  # not written when unset


def test_report_endpoint_returns_the_fields_at_the_top_level(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from fastapi.testclient import TestClient

    from app.db import get_db
    from app.main import app
    from tests.test_api import SECRET, bearer

    monkeypatch.setenv("SUPABASE_JWT_SECRET", SECRET)
    get_settings.cache_clear()
    db = Db(FakeSupabase())
    s = asyncio.run(db.insert_session("user-1", 1, {"title": "T", "questions": []}, {"title": "R"}))
    deltas = compute_deltas(3.0, {"structure": 3.0}, [attempt(1, 2.0, 2.0, [])])
    asyncio.run(
        db.insert_report(
            Report(
                interview_id=s["id"],
                overall_score=3.0,
                criteria={"structure": 3.0},
                questions=[],
                analysis=AnalysisOutput(summary="s"),
                prompt_version="analyze-v3",
                interview_summary="Summary.",
                progress={"summary": "p"},
                deltas=deltas,
            )
        )
    )

    async def dep() -> Db:
        return db

    app.dependency_overrides[get_db] = dep
    try:
        with TestClient(app) as c:
            body = c.get(f"/api/sessions/{s['id']}/report", headers=bearer()).json()
    finally:
        app.dependency_overrides.clear()
        get_settings.cache_clear()
    assert body["interview_summary"] == "Summary." and body["progress"] == {"summary": "p"}
    assert body["deltas"]["overall"] == {"vs_previous": 1.0, "vs_first": 1.0}
    assert body["deltas"]["criteria"]["structure"] == {"vs_previous": 1.0, "vs_first": 1.0}


def test_call_socket_loads_the_earlier_attempts(monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    import app.routes.call as call_route
    from app.db import get_db
    from app.main import app
    from app.routes.call import get_bridge_factory
    from tests.fakes.ws import FakeBridge
    from tests.test_ws_call import SECRET, token
    from tests.v3_seed import RUBRIC, snapshot

    monkeypatch.setenv("SUPABASE_JWT_SECRET", SECRET)
    get_settings.cache_clear()
    db = Db(FakeSupabase())

    async def seed() -> str:
        for score in (2.0, 3.0):
            done = await db.insert_session("user-1", 7, snapshot(), RUBRIC)
            await db.set_status(done["id"], "COMPLETE", ended=True)
            await db.insert_report(
                Report(
                    interview_id=done["id"],
                    overall_score=score,
                    criteria={"depth": score},
                    questions=[],
                    analysis=AnalysisOutput(summary="s"),
                    prompt_version="v",
                )
            )
        other = await db.insert_session("user-1", 8, snapshot(), RUBRIC)  # another interview
        await db.set_status(other["id"], "COMPLETE", ended=True)
        return str((await db.insert_session("user-1", 7, snapshot(), RUBRIC))["id"])

    sid = asyncio.run(seed())
    seen: list[Any] = []
    real = call_route.Brain

    def capture(*a: Any, **kw: Any) -> Any:
        seen.append(kw.get("previous_attempts"))
        return real(*a, **kw)

    monkeypatch.setattr(call_route, "Brain", capture)

    async def dep() -> Db:
        return db

    app.dependency_overrides[get_db] = dep
    app.dependency_overrides[get_bridge_factory] = lambda: lambda c, s: FakeBridge(c)
    try:
        with TestClient(app) as c, c.websocket_connect("/ws/call") as ws:
            ws.send_text(json.dumps({"event": "auth", "session_id": sid, "token": token()}))
            assert json.loads(ws.receive_text())["event"] == "progress"
            ws.send_text(json.dumps({"event": "end"}))
            while json.loads(ws.receive_text())["event"] != "ended":
                pass
    finally:
        app.dependency_overrides.clear()
        get_settings.cache_clear()
    assert [p["overall_score"] for p in seen[0]] == [2.0, 3.0]  # this interview only, oldest first
