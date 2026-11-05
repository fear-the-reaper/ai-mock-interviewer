"""AMI-62: the IMG question bank (docs/content/img-question-bank.md), seeded by
supabase/migrations/0007_img_question_bank.sql. The migration runs twice on a local Postgres in
scripts/check_migrations.sh (with supabase/tests/40_checks_0007.sql); these tests check its
content against the document, the curation rules, and the API with about 250 starters."""

from __future__ import annotations

import difflib
import re
import time
from typing import Any

from fastapi.testclient import TestClient

from app.db import Db
from app.interview_model import InterviewIn, QuestionIn, normalize_tags
from app.routes import api as api_routes
from tests.fakes import lm as fake
from tests.img_bank_doc import (
    MIGRATION,
    RUBRIC_TITLE,
    existing_starter_texts,
    migration_doc,
    parse_doc,
    seed_img_bank,
)
from tests.residency_doc import migration_doc as migration_0006
from tests.residency_doc import seed_residency
from tests.test_api import bearer, client, db  # noqa: F401  (fixtures)
from tests.v3_seed import seed_profile, seed_starters

TITLES = [
    "IMG residency: motivation and fit",
    "IMG residency: your path",
    "IMG residency: behavioural",
    "IMG residency: patients and teams",
    "IMG residency: ethics and professionalism",
    "IMG residency: the program director's rapid round",
]


def _norm(s: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", s.lower()).split())


# ---- the migration's content -------------------------------------------------------------------


def test_migration_inserts_the_curated_document_exactly() -> None:
    doc, sql = parse_doc(), migration_doc()
    assert sql == {k: doc[k] for k in ("rubric_title", "questions", "interviews")}
    assert sql["rubric_title"] == RUBRIC_TITLE == migration_0006()["rubric"]["title"]


def test_counts_unique_texts_key_points_and_tags() -> None:
    doc = parse_doc()
    qs = doc["questions"]
    assert len(qs) == doc["kept"] == 197
    assert len({q["question"] for q in qs}) == len(qs)
    assert len({_norm(q["question"]) for q in qs}) == len(qs)
    themes = set(doc["themes"])
    assert len(themes) == 21 and {"residency", "img"}.isdisjoint(themes)
    for q in qs:
        assert q["tags"][:2] == ["residency", "img"], q["question"]
        assert 1 <= len(q["tags"][2:]) <= 2 and set(q["tags"][2:]) <= themes, q
        assert normalize_tags(q["tags"]) == q["tags"]
        assert len(q["key_points"]) == 3, q["question"]
        assert all(p and p == p.strip() and " · " not in p for p in q["key_points"])
        QuestionIn(**q)  # within the API's limits: text 500, key points 8 x 200, tags 10 x 30
    used = {t for q in qs for t in q["tags"][2:]}
    assert used == themes  # every theme tag in the list is used


def test_interviews_are_six_of_six_from_the_bank_on_the_residency_rubric() -> None:
    doc = parse_doc()
    bank = {q["question"] for q in doc["questions"]}
    assert [iv["title"] for iv in doc["interviews"]] == TITLES
    asked: list[str] = []
    for iv in doc["interviews"]:
        assert len(iv["questions"]) == 6 and set(iv["questions"]) <= bank, iv["title"]
        assert iv["tags"][:2] == ["residency", "img"] and normalize_tags(iv["tags"]) == iv["tags"]
        assert iv["interviewer_persona"].startswith(
            "Dr. Anita Kapoor, program director of a community residency program that trains "
            "many international medical graduates. "
        )
        InterviewIn(
            title=iv["title"],
            interviewer_persona=iv["interviewer_persona"],
            question_ids=list(range(1, 7)),
            rubric_id="r",
            tags=iv["tags"],
        )
        asked += iv["questions"]
    assert len(set(asked)) == 36  # no question in two interviews


def test_interview_4_of_0006_is_left_as_it_is() -> None:
    old = {iv["title"]: iv for iv in migration_0006()["interviews"]}
    assert "Residency for international medical graduates" in old
    assert set(TITLES).isdisjoint(old)
    sql = MIGRATION.read_text()
    code = re.sub(r"\$imgbank\$.*?\$imgbank\$", "", sql, flags=re.S)
    code = re.sub(r"--[^\n]*", "", code)
    assert "Residency for international medical graduates" not in code


def test_no_overlap_with_the_existing_starters() -> None:
    existing = existing_starter_texts()
    assert len(existing) == 48
    for q in parse_doc()["questions"]:
        for old in existing:
            ratio = difflib.SequenceMatcher(None, _norm(q["question"]), _norm(old)).ratio()
            assert _norm(q["question"]) != _norm(old) and ratio < 0.9, (q["question"], old)


ILLEGAL = re.compile(
    r"\b(married|marital|spouse|husband|wife|partner|children|kids|pregnan\w*|religio\w*|church|"
    r"pray\w*|how old|your age|born|nationality|ethnicity|where are you from|family plans)\b",
    re.I,
)
RANK = re.compile(
    r"\brank (us|our|this|the program|programs?)\b|\bother (programs|specialt\w*)\b|"
    r"\b(applying|applied) to\b",
    re.I,
)
QUIZ = re.compile(
    r"\b(differential|side effects?|coagulation|guidelines?|hemoglobin|hyponatr\w*|mmhg|"
    r"blood pressure of|bp of|dose of|treatment of|exacerbation|cascade|mechanism of|first-line)\b"
    r"|\b\d{2,3}/\d{2,3}\b",
    re.I,
)


def test_none_of_the_excluded_categories_slipped_in() -> None:
    doc = parse_doc()
    for q in doc["questions"]:
        text = q["question"]
        assert not ILLEGAL.search(text), text
        assert not RANK.search(text), text
        assert not QUIZ.search(text), text
    reasons = {e["reason"] for e in doc["excluded"]}
    assert len(doc["excluded"]) == 16 and len(reasons) == 4
    # the patterns do catch what was excluded for those reasons
    for e in doc["excluded"]:
        if e["reason"].startswith("medical-knowledge"):
            assert QUIZ.search(e["question"]) or "ICU" in e["question"], e
        if "NRMP" in e["reason"]:
            assert re.search(r"\brank\b|applying", e["question"], re.I), e


def test_migration_is_idempotent_with_no_generated_ids() -> None:
    sql = MIGRATION.read_text()
    code = re.sub(r"\$imgbank\$.*?\$imgbank\$", "", sql, flags=re.S)
    code = re.sub(r"--[^\n]*", "", code)
    assert not re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-", sql)
    assert not re.search(r"\bid\s*=\s*\d", code)
    assert "r.data->>'title' = doc->>'rubric_title'" in code
    assert "x.owner_id is null and x.question = s.q->>'question'" in code
    assert code.count("x.owner_id is null and x.title = ") >= 2
    assert code.count("insert into public.") == 3  # questions, interviews, items: no rubric
    # inserts only when missing: questions and interviews by text or title, items on conflict
    assert (
        "where not exists (\n    select 1 from public.questions x where x.owner_id is null" in code
    )
    assert (
        "where not exists (\n    select 1 from public.interviews x where x.owner_id is null" in code
    )
    assert "on conflict do nothing" in code
    assert code.count("raise exception") == 2  # no rubric; anything incomplete
    for word in ("update ", "delete ", "drop ", "alter ", "truncate ", "grant "):
        assert word not in code.lower(), word


# ---- the API with about 250 starters --------------------------------------------------------


def _seed_all(db: Db, own: int = 0) -> dict[str, Any]:  # noqa: F811
    seed_profile(db, "new-user")
    general = seed_starters(db)
    residency = seed_residency(db)
    img = seed_img_bank(db, residency["rubric_id"])
    for i in range(own):
        db.c.tables["questions"].append(
            {
                "id": db.c.next_id("questions"),
                "owner_id": "new-user",
                "question": f"My own question {i}?",
                "key_points": ["k"],
                "tags": ["mine"],
                "created_at": f"2026-11-0{1 + i % 4}T00:{i // 60:02d}:{i % 60:02d}+00:00",
                "updated_at": "2026-11-01T00:00:00+00:00",
            }
        )
    return {"general": general, "residency": residency, "img": img}


def test_a_new_user_sees_the_img_interviews_and_questions(
    client: TestClient,  # noqa: F811
    db: Db,  # noqa: F811
) -> None:
    _seed_all(db)
    h = bearer("new-user")
    interviews = client.get("/api/interviews", headers=h).json()
    titles = [i["title"] for i in interviews]
    assert titles[0] == "General interview" and titles[-6:] == TITLES  # after 0006's eight
    assert len(interviews) == 15 and all(i["shared"] for i in interviews)
    for row in interviews[-6:]:
        assert row["question_count"] == 6 and row["rubric_title"] == RUBRIC_TITLE
    img = client.get("/api/interviews?tag=img", headers=h).json()
    assert [i["title"] for i in img] == ["Residency for international medical graduates", *TITLES]
    # 197 + the 6 of 0006's IMG interview carry `img`; two pages of 200 cover them all
    page1 = client.get("/api/questions?tag=img&limit=200", headers=h).json()
    page2 = client.get(
        f"/api/questions?tag=img&limit=200&before={page1[-1]['created_at']}", headers=h
    ).json()
    rows = page1 + page2
    assert len(page1) == 200 and len(rows) == 203 and len({r["id"] for r in rows}) == 203
    assert all(r["shared"] and r["used_in"] == 0 and len(r["key_points"]) == 3 for r in rows)
    bank_order = [q["question"] for q in migration_doc()["questions"]]
    assert [r["question"] for r in rows if r["question"] in set(bank_order)] == bank_order


def test_starting_an_img_interview_snapshots_its_persona_and_rubric(
    client: TestClient,  # noqa: F811
    db: Db,  # noqa: F811
) -> None:
    seeded = _seed_all(db)
    fake.reset()
    h = bearer("new-user", name="Priya Shah")
    iid = seeded["img"]["interviews"][TITLES[1]]
    r = client.post("/api/sessions", json={"interview_id": iid}, headers=h)
    assert r.status_code == 201, r.text
    row = client.get(f"/api/sessions/{r.json()['id']}", headers=h).json()
    iv = migration_doc()["interviews"][1]
    snap = row["interview_snapshot"]
    assert snap["title"] == TITLES[1] and snap["interviewer_persona"] == iv["interviewer_persona"]
    assert [q["question"] for q in snap["questions"]] == iv["questions"]
    assert all(len(q["key_points"]) == 3 for q in snap["questions"])
    assert row["rubric_snapshot"] == migration_0006()["rubric"]
    fake.reset()


def test_questions_page_and_practise_next_stay_fast_with_the_whole_bank(
    client: TestClient,  # noqa: F811
    db: Db,  # noqa: F811
    monkeypatch: Any,
) -> None:
    """Item 6: 245 starters plus 100 of the user's own questions."""
    seeded = _seed_all(db, own=100)
    h = bearer("new-user", name="Priya Shah")
    t0 = time.perf_counter()
    page = client.get("/api/questions?limit=200", headers=h)
    list_ms = (time.perf_counter() - t0) * 1000
    assert page.status_code == 200 and len(page.json()) == 200  # the page is capped at 200
    # a finished session on the rapid round, with one improvement on its first question
    iid = seeded["img"]["interviews"][TITLES[5]]
    sid = client.post("/api/sessions", json={"interview_id": iid}, headers=h).json()["id"]
    snap_q = client.get(f"/api/sessions/{sid}", headers=h).json()["interview_snapshot"]
    db.c.tables.setdefault("reports", []).append(
        {
            "session_id": sid,
            "overall_score": 3.0,
            "criteria": {"professionalism": 3.0},
            "analysis": {
                "summary": "s",
                "improvements": [
                    {
                        "text": "Be concrete",
                        "how_to_fix": "h",
                        "question_ids": [snap_q["questions"][0]["id"]],
                    }
                ],
            },
            "prompt_version": "analyze-v6",
        }
    )
    seen: list[int] = []
    real = api_routes.practise_next

    def spy(library: Any, *args: Any) -> Any:
        seen.append(len(library))
        t = time.perf_counter()
        out = real(library, *args)
        seen.append(int((time.perf_counter() - t) * 1_000_000))
        return out

    monkeypatch.setattr(api_routes, "practise_next", spy)
    t0 = time.perf_counter()
    report = client.get(f"/api/sessions/{sid}/report", headers=h)
    report_ms = (time.perf_counter() - t0) * 1000
    assert report.status_code == 200, report.text
    assert seen[0] == 345  # the whole library, not the newest 200
    suggestions = report.json()["practise_next"]
    assert len(suggestions) == 3 and all("strengths-weaknesses" in s["tags"] for s in suggestions)
    print(
        f"\nAMI-62 timings: GET /api/questions?limit=200 {list_ms:.0f} ms; "
        f"GET /sessions/{{id}}/report {report_ms:.0f} ms; practise_next over {seen[0]} "
        f"questions {seen[1]} µs"
    )
    assert list_ms < 2000 and report_ms < 2000 and seen[1] < 50_000
