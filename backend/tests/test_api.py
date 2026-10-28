"""REST contract v3 (docs/wave10-product.md §2, AMI-37) against the fake Supabase and a short fake
JWT secret: questions, interviews (templates), rubrics, sessions and reports."""

import asyncio
import time
from collections import Counter
from collections.abc import Iterator
from typing import Any

import jwt
import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.db import Db, get_db
from app.main import app
from app.models import AnalysisOutput, CriterionScore, GradeOutput, QuestionResult, Report
from tests.fakes.supabase import FakeSupabase
from tests.v3_seed import RUBRIC, STARTER_PERSONA, seed_profile, seed_starters

SECRET = "jwt-test-secret"
# An old bank file, as users may still import one.
BANK: dict[str, Any] = {
    "title": "General",
    "greeting": "Hi.",
    "closing": "Bye.",
    "questions": [{"id": "q1", "text": "Tell me about yourself.", "key_points": ["role"]}],
}


def bearer(user: str = "user-1", *, name: str | None = "Test User") -> dict[str, str]:
    """A signed test token; `name` is the account's user_metadata.full_name (AMI-32)."""
    claims: dict[str, Any] = {"sub": user, "aud": "authenticated", "exp": int(time.time()) + 60}
    if name is not None:
        claims["user_metadata"] = {"full_name": name}
    t = jwt.encode(claims, SECRET, "HS256")
    return {"Authorization": f"Bearer {t}"}


@pytest.fixture
def db() -> Db:
    return Db(FakeSupabase())


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, db: Db) -> Iterator[TestClient]:
    monkeypatch.setenv("SUPABASE_JWT_SECRET", SECRET)
    get_settings.cache_clear()

    async def fake_db() -> Db:
        return db

    app.dependency_overrides[get_db] = fake_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    get_settings.cache_clear()


@pytest.fixture
def starters(db: Db) -> dict[str, Any]:
    for user in ("user-1", "user-2"):
        seed_profile(db, user)  # AMI-36: a session needs a profile row
    return seed_starters(db)


def test_requires_bearer(client: TestClient) -> None:
    assert client.get("/api/questions").status_code == 401
    assert client.get("/api/questions", headers={"Authorization": "Bearer nope"}).status_code == 401


def test_old_endpoints_are_gone(client: TestClient) -> None:
    assert client.get("/api/banks", headers=bearer()).status_code == 404
    assert client.post("/api/banks", json=BANK, headers=bearer()).status_code == 404


# ---- questions ---------------------------------------------------------------------------------


def test_questions_crud_tags_search_and_starters(client: TestClient, starters: dict) -> None:
    h = bearer()
    r = client.post(
        "/api/questions",
        json={
            "question": "  How would you  design a cache? ",
            "key_points": ["TTL", " "],
            "tags": ["System Design", "system design"],
        },
        headers=h,
    )
    assert r.status_code == 201
    mine = r.json()
    assert mine["question"] == "How would you design a cache?" and mine["key_points"] == ["TTL"]
    assert mine["tags"] == ["system design"] and mine["shared"] is False
    assert set(mine) == {
        "id",
        "question",
        "key_points",
        "tags",
        "shared",
        "created_at",
        "updated_at",
    }
    listed = client.get("/api/questions", headers=h).json()
    assert [x["id"] for x in listed][0] == mine["id"]  # newest first
    assert {x["id"] for x in listed if x["shared"]} == set(starters["question_ids"])
    assert [
        x["id"] for x in client.get("/api/questions?tag=System%20Design", headers=h).json()
    ] == [mine["id"]]
    assert len(client.get("/api/questions?tag=behavioural", headers=h).json()) == 4
    assert [x["id"] for x in client.get("/api/questions?q=CACHE", headers=h).json()] == [mine["id"]]
    assert client.get("/api/questions", headers=bearer("user-2")).json()[0]["shared"] is True
    p = client.patch(f"/api/questions/{mine['id']}", json={"tags": ["caching"]}, headers=h)
    assert p.status_code == 200 and p.json()["tags"] == ["caching"]
    assert p.json()["question"] == "How would you design a cache?"  # partial
    starter = starters["question_ids"][0]
    assert (
        client.patch(f"/api/questions/{starter}", json={"tags": []}, headers=h).status_code == 403
    )
    assert (
        client.patch(f"/api/questions/{mine['id']}", json={}, headers=bearer("user-2")).status_code
        == 404
    )
    assert client.delete(f"/api/questions/{starter}", headers=h).status_code == 403
    assert client.delete(f"/api/questions/{mine['id']}", headers=h).status_code == 204


@pytest.mark.parametrize(
    "body",
    [
        {"question": ""},
        {"question": "x" * 501},
        {"question": "Q", "key_points": [f"k{i}" for i in range(9)]},
        {"question": "Q", "key_points": ["k" * 201]},
        {"question": "Q", "tags": ["t" * 31]},
        {"question": "Q", "tags": [f"t{i}" for i in range(11)]},
        {"question": "Q", "tags": ["a,b"]},
    ],
)
def test_question_validation(client: TestClient, body: dict) -> None:
    assert client.post("/api/questions", json=body, headers=bearer()).status_code == 422


def test_question_in_use_cannot_be_deleted(client: TestClient, starters: dict) -> None:
    h = bearer()
    qid = client.post("/api/questions", json={"question": "Mine?"}, headers=h).json()["id"]
    iv = client.post(
        "/api/interviews",
        json={"title": "Mine", "question_ids": [qid], "rubric_id": starters["rubric_id"]},
        headers=h,
    ).json()
    r = client.delete(f"/api/questions/{qid}", headers=h)
    assert r.status_code == 409 and r.json() == {
        "detail": "question_in_use",
        "interviews": [iv["id"]],
    }
    assert client.delete(f"/api/interviews/{iv['id']}", headers=h).status_code == 204
    assert client.delete(f"/api/questions/{qid}", headers=h).status_code == 204


def test_import_questions_from_a_list_or_an_old_bank(client: TestClient) -> None:
    h = bearer()
    r = client.post(
        "/api/questions/import",
        json=[{"question": "A?", "tags": ["x"]}, {"question": "B?", "key_points": ["k"]}],
        headers=h,
    )
    assert r.status_code == 201 and [x["question"] for x in r.json()] == ["A?", "B?"]
    r = client.post("/api/questions/import", json=BANK, headers=h)
    assert r.status_code == 201
    assert r.json()[0]["question"] == "Tell me about yourself." and r.json()[0]["key_points"] == [
        "role"
    ]
    assert client.post("/api/questions/import", json=[], headers=h).status_code == 422
    bad = client.post("/api/questions/import", json=[{"question": ""}], headers=h)
    assert bad.status_code == 422 and "question 1" in bad.json()["detail"]


# ---- interviews ---------------------------------------------------------------------------------


def _interview(client: TestClient, starters: dict, **over: Any) -> dict:
    body = {
        "title": "Backend loop",
        "interviewer_persona": "Sam, a calm staff engineer.",
        "question_ids": starters["question_ids"][:2],
        "rubric_id": starters["rubric_id"],
        "tags": ["Backend"],
        **over,
    }
    r = client.post("/api/interviews", json=body, headers=over.pop("headers", bearer()))
    assert r.status_code == 201, r.text
    return r.json()


def test_interview_templates_crud(client: TestClient, starters: dict) -> None:
    h = bearer()
    qid = client.post("/api/questions", json={"question": "Mine?"}, headers=h).json()["id"]
    iv = _interview(client, starters, question_ids=[qid, starters["question_ids"][3]])
    assert iv["question_ids"] == [qid, starters["question_ids"][3]]
    assert [q["id"] for q in iv["questions"]] == iv["question_ids"]
    assert iv["tags"] == ["backend"] and iv["shared"] is False and iv["question_count"] == 2
    assert iv["rubric_title"] == "General interview" and iv["attempts"] == 0
    listed = client.get("/api/interviews", headers=h).json()
    assert [(x["id"], x["shared"]) for x in listed] == [
        (iv["id"], False),
        (starters["interview_id"], True),
    ]
    starter = next(x for x in listed if x["shared"])
    assert starter["question_count"] == 4 and starter["interviewer_persona"] == STARTER_PERSONA
    assert [x["id"] for x in client.get("/api/interviews?tag=general", headers=h).json()] == [
        starters["interview_id"]
    ]
    full = client.get(f"/api/interviews/{starters['interview_id']}", headers=h).json()
    assert [q["id"] for q in full["questions"]] == starters["question_ids"]
    p = client.patch(
        f"/api/interviews/{iv['id']}",
        json={"title": "Renamed", "question_ids": [starters["question_ids"][3], qid]},
        headers=h,
    )
    assert p.status_code == 200 and p.json()["title"] == "Renamed"
    assert p.json()["question_ids"] == [starters["question_ids"][3], qid]
    assert p.json()["interviewer_persona"] == "Sam, a calm staff engineer."  # untouched
    sid = starters["interview_id"]
    assert client.patch(f"/api/interviews/{sid}", json={"title": "x"}, headers=h).status_code == 403
    assert client.delete(f"/api/interviews/{sid}", headers=h).status_code == 403
    assert client.get(f"/api/interviews/{iv['id']}", headers=bearer("user-2")).status_code == 404
    assert client.delete(f"/api/interviews/{iv['id']}", headers=bearer("user-2")).status_code == 404


def test_interview_parts_must_be_own_or_starter(client: TestClient, starters: dict) -> None:
    other_q = client.post("/api/questions", json={"question": "Theirs?"}, headers=bearer("user-2"))
    other_r = client.post("/api/rubrics", json=RUBRIC, headers=bearer("user-2"))
    base = {
        "title": "T",
        "question_ids": starters["question_ids"][:1],
        "rubric_id": starters["rubric_id"],
    }
    h = bearer()
    assert (
        client.post(
            "/api/interviews", json={**base, "question_ids": [other_q.json()["id"]]}, headers=h
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/interviews", json={**base, "rubric_id": other_r.json()["id"]}, headers=h
        ).status_code
        == 422
    )
    assert (
        client.post("/api/interviews", json={**base, "question_ids": []}, headers=h).status_code
        == 422
    )
    dup = starters["question_ids"][:1] * 2
    assert (
        client.post("/api/interviews", json={**base, "question_ids": dup}, headers=h).status_code
        == 422
    )
    many = [
        client.post("/api/questions", json={"question": f"Q{i}?"}, headers=h).json()["id"]
        for i in range(16)
    ]
    assert (
        client.post("/api/interviews", json={**base, "question_ids": many}, headers=h).status_code
        == 422
    )
    assert client.post("/api/interviews", json={**base, "title": ""}, headers=h).status_code == 422
    assert (
        client.post(
            "/api/interviews", json={**base, "interviewer_persona": "p" * 601}, headers=h
        ).status_code
        == 422
    )


# ---- rubrics -----------------------------------------------------------------------------------


def test_rubrics_patch_and_delete_rules(client: TestClient, starters: dict) -> None:
    h = bearer()
    mine = client.post("/api/rubrics", json=RUBRIC, headers=h).json()
    assert mine["shared"] is False
    r = client.patch(f"/api/rubrics/{mine['id']}", json={**RUBRIC, "title": "R2"}, headers=h)
    assert r.status_code == 200 and r.json()["data"]["title"] == "R2"
    assert (
        client.patch(f"/api/rubrics/{starters['rubric_id']}", json=RUBRIC, headers=h).status_code
        == 403
    )
    assert client.delete(f"/api/rubrics/{starters['rubric_id']}", headers=h).status_code == 403
    iv = _interview(client, starters, rubric_id=mine["id"])
    r = client.delete(f"/api/rubrics/{mine['id']}", headers=h)
    assert r.status_code == 409 and r.json() == {
        "detail": "rubric_in_use",
        "interviews": [iv["id"]],
    }
    rubrics = client.get("/api/rubrics", headers=h).json()
    assert [(x["id"], x["shared"]) for x in rubrics] == [
        (mine["id"], False),
        (starters["rubric_id"], True),
    ]


# ---- sessions ----------------------------------------------------------------------------------


def test_create_session_snapshots_the_interview(client: TestClient, db: Db, starters: dict) -> None:
    h = bearer()
    body = {
        "interview_id": starters["interview_id"],
        "rubric_edits": [{"id": "structure", "weight": 3}],
    }
    r = client.post("/api/sessions", json=body, headers=h)
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    row = client.get(f"/api/sessions/{sid}", headers=h).json()
    snap = row["interview_snapshot"]
    assert snap["title"] == "General interview" and snap["interviewer_persona"] == STARTER_PERSONA
    assert snap["tags"] == ["behavioural", "general"]
    assert [q["id"] for q in snap["questions"]] == [str(i) for i in starters["question_ids"]]
    assert set(snap["questions"][0]) == {"id", "question", "key_points", "tags"}
    assert row["interview_id"] == starters["interview_id"] and row["status"] == "IN_PROGRESS"
    assert (
        next(c for c in row["rubric_snapshot"]["criteria"] if c["id"] == "structure")["weight"] == 3
    )
    assert "intro" not in snap  # AMI-37: no intro stage
    # AMI-38: the opening (fake opening-v1 here) ends with question 1, as written; the closing
    assert row["opening"].endswith(snap["questions"][0]["question"])
    assert row["opening"].startswith("Hi, thanks for joining. This is a fake introduction.")
    assert row["closing"] == "Thanks. I'll put your feedback together now."
    assert client.get(f"/api/sessions/{sid}", headers=bearer("user-2")).status_code == 404


def test_create_session_errors(client: TestClient, starters: dict) -> None:
    body = {"interview_id": starters["interview_id"]}
    for h in (bearer(name=None), bearer(name="  ")):
        r = client.post("/api/sessions", json=body, headers=h)
        assert r.status_code == 422 and r.json() == {"detail": "name_required"}
    assert (
        client.post("/api/sessions", json={"interview_id": 999}, headers=bearer()).status_code
        == 404
    )
    bad = {**body, "rubric_edits": [{"id": "nope"}]}
    assert client.post("/api/sessions", json=bad, headers=bearer()).status_code == 422
    no_profile = client.post("/api/sessions", json=body, headers=bearer("user-3"))
    assert no_profile.status_code == 422 and no_profile.json() == {"detail": "profile_required"}


def test_sessions_list_attempts_progress_and_report(
    client: TestClient, db: Db, starters: dict
) -> None:
    h = bearer()
    iid = starters["interview_id"]
    sids = [
        client.post("/api/sessions", json={"interview_id": iid}, headers=h).json()["id"]
        for _ in range(3)
    ]
    client.post("/api/sessions", json={"interview_id": iid}, headers=bearer("user-2"))

    async def finish(sid: str, score: float) -> None:
        await db.set_status(sid, "COMPLETE", ended=True)
        await db.insert_report(
            Report(
                interview_id=sid,
                overall_score=score,
                criteria={"structure": score},
                questions=[],
                analysis=AnalysisOutput(summary="s"),
                prompt_version="analyze-v2.1",
            )
        )

    asyncio.run(finish(sids[0], 2.5))
    asyncio.run(finish(sids[2], 3.5))
    asyncio.run(db.set_status(sids[1], "ABORTED", ended=True))
    counted = Counter[str]()
    real_table = db.c.table
    db.c.table = lambda name: (counted.update([name]), real_table(name))[1]  # type: ignore[method-assign]
    rows = client.get("/api/sessions", headers=h).json()
    assert counted == Counter({"sessions": 1, "reports": 1})  # one score query per page
    assert [r["id"] for r in rows] == sids[::-1]
    assert set(rows[0]) == {
        "id",
        "interview_id",
        "title",
        "status",
        "started_at",
        "ended_at",
        "overall_score",
    }
    assert {r["id"]: r["overall_score"] for r in rows} == {
        sids[0]: 2.5,
        sids[1]: None,
        sids[2]: 3.5,
    }
    assert all(r["title"] == "General interview" and r["interview_id"] == iid for r in rows)
    assert len(client.get(f"/api/sessions?interview_id={iid}&limit=2", headers=h).json()) == 2
    assert client.get("/api/sessions?interview_id=999", headers=h).json() == []
    listed = client.get("/api/interviews", headers=h).json()
    assert next(x for x in listed if x["id"] == iid)["attempts"] == 3  # the caller's only
    prog = client.get(f"/api/interviews/{iid}/progress", headers=h).json()
    assert [(p["session_id"], p["overall_score"], p["criteria"]) for p in prog] == [
        (sids[0], 2.5, {"structure": 2.5}),
        (sids[2], 3.5, {"structure": 3.5}),
    ]
    assert client.get("/api/interviews/999/progress", headers=h).status_code == 404
    rep = client.get(f"/api/sessions/{sids[0]}/report", headers=h)
    assert rep.status_code == 200 and rep.json()["session_id"] == sids[0]
    assert rep.json()["interview_id"] == sids[0]  # the field keeps its old name
    assert client.get(f"/api/sessions/{sids[1]}/report", headers=h).status_code == 404


def test_session_questions_and_report(client: TestClient, db: Db, starters: dict) -> None:
    h = bearer()
    sid = client.post(
        "/api/sessions", json={"interview_id": starters["interview_id"]}, headers=h
    ).json()["id"]
    assert client.get(f"/api/sessions/{sid}/questions", headers=h).json() == []
    q = QuestionResult(
        position=1,
        question_id=str(starters["question_ids"][0]),
        asked_text="Tell me about a challenge.",
        result=GradeOutput(transcript="t", criteria=[CriterionScore(id="structure", score=3)]),
        score=3.0,
        status="graded",
        prompt_version="grade-v1",
    )
    asyncio.run(db.upsert_question(sid, q))
    qs = client.get(f"/api/sessions/{sid}/questions", headers=h).json()
    assert qs[0]["question_id"] == str(starters["question_ids"][0]) and qs[0]["score"] == 3.0
    assert client.get(f"/api/sessions/{sid}/questions", headers=bearer("user-2")).status_code == 404


def test_cors_allows_frontend_origin(client: TestClient) -> None:
    r = client.options(
        "/api/questions",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"},
    )
    assert r.headers.get("access-control-allow-origin") == "http://localhost:5173"


def test_greeting_name_comes_from_first_name() -> None:
    from app.auth import greeting_name

    meta = {"first_name": " Mary  Ann ", "full_name": "Mary Ann Smith"}
    assert greeting_name({"user_metadata": meta}) == "Mary Ann"
    assert greeting_name({"user_metadata": {"full_name": "Sam Lee"}}) == "Sam"
    assert greeting_name({}) is None
