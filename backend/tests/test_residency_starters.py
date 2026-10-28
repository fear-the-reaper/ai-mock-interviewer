"""AMI-46: the owner-approved US residency starters (docs/content/residency-starters.md), seeded by
supabase/migrations/0006_residency_starters.sql. The migration itself runs twice on a local
Postgres in scripts/check_migrations.sh (with supabase/tests/30_checks_0006.sql); these tests
check its content against the document and the API against a fake Supabase seeded the same way."""

from __future__ import annotations

import re
from typing import Any

from fastapi.testclient import TestClient

from app.db import Db
from app.interview_model import InterviewIn, QuestionIn, normalize_tags
from app.lm.prompts.persona import persona_text
from app.models import Rubric
from tests.fakes import lm as fake
from tests.residency_doc import MIGRATION, RUBRIC_TITLE, migration_doc, parse_doc, seed_residency
from tests.test_api import bearer, client, db  # noqa: F401  (fixtures)
from tests.v3_seed import seed_profile, seed_starters

CORE = "Residency: core interview"
TITLES = [
    CORE,
    "Residency: ethics and situational scenarios",
    "Residency: program director deep-dive",
    "Residency for international medical graduates",
    "Internal Medicine residency",
    "Family Medicine residency",
    "Pediatrics residency",
    "Psychiatry residency",
]


def _questions(doc: dict[str, Any]) -> list[dict[str, Any]]:
    return [q for iv in doc["interviews"] for q in iv["questions"]]


# ---- the migration's content -------------------------------------------------------------------


def test_migration_inserts_the_approved_document_exactly() -> None:
    assert migration_doc() == parse_doc()


def test_counts_key_points_tags_and_shapes() -> None:
    doc = migration_doc()
    rubric = Rubric.model_validate(doc["rubric"])  # the app's rubric model accepts it
    assert rubric.title == RUBRIC_TITLE
    assert [(c.id, c.weight) for c in rubric.criteria] == [
        ("professionalism", 2),
        ("communication", 2),
        ("insight", 1),
        ("teamwork", 1),
        ("motivation", 1),
    ]
    assert set(doc["rubric"]) == {"title", "criteria"}  # the General rubric's shape
    assert all(set(c) == {"id", "name", "weight", "description"} for c in doc["rubric"]["criteria"])
    assert [iv["title"] for iv in doc["interviews"]] == TITLES
    assert [len(iv["questions"]) for iv in doc["interviews"]] == [6, 6, 6, 6, 5, 5, 5, 5]
    qs = _questions(doc)
    assert len(qs) == 44 and len({q["question"] for q in qs}) == 44  # looked up by text
    for q in qs:
        assert len(q["key_points"]) == 3 and "residency" in q["tags"], q["question"]
        assert all(" · " not in p and p == p.strip() and p for p in q["key_points"])
        assert normalize_tags(q["tags"]) == q["tags"]  # what the API would store
        QuestionIn(**q)  # within the API's limits (text 500, key points 8 x 200, tags 10 x 30)
    for iv in doc["interviews"]:
        assert "residency" in iv["tags"] and normalize_tags(iv["tags"]) == iv["tags"]
        assert re.match(r"^Dr\. [A-Z][a-z]+ [A-Z][a-z]+, ", iv["interviewer_persona"])
        InterviewIn(
            title=iv["title"],
            interviewer_persona=iv["interviewer_persona"],
            question_ids=list(range(1, len(iv["questions"]) + 1)),
            rubric_id="r",
            tags=iv["tags"],
        )


def test_migration_is_idempotent_with_no_generated_ids() -> None:
    sql = MIGRATION.read_text()
    code = re.sub(r"\$residency\$.*?\$residency\$", "", sql, flags=re.S)
    code = re.sub(r"--[^\n]*", "", code)
    assert not re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-", sql)  # no fixed uuids
    assert not re.search(r"\bid\s*=\s*\d", code)  # no fixed identity ids
    # rows are found by title (rubric, interviews) or text (questions), among starters only
    assert "r.data->>'title' = doc->'rubric'->>'title'" in code
    assert code.count("x.owner_id is null and x.title = ") >= 2
    assert "x.owner_id is null and x.question = s.q->>'question'" in code
    # every insert is guarded: three `where not exists`, the items `on conflict do nothing`
    assert code.count("insert into public.") == 4
    assert code.count("where not exists") == 3 and "on conflict do nothing" in code
    assert "if v_rubric is null then" in code
    for word in ("update ", "delete ", "drop ", "alter ", "truncate ", "grant "):
        assert word not in code.lower(), word
    assert "raise exception" in code  # any mismatch rolls the whole block back


# ---- the API, for a new user -------------------------------------------------------------------


def _seed(db: Db) -> dict[str, Any]:  # noqa: F811
    seed_profile(db, "new-user")
    general = seed_starters(db)
    return {"general": general, **seed_residency(db)}


def test_a_new_user_sees_the_starters_with_flags_tags_and_used_in(
    client: TestClient,  # noqa: F811
    db: Db,  # noqa: F811
) -> None:
    seeded = _seed(db)
    h = bearer("new-user")
    interviews = client.get("/api/interviews", headers=h).json()
    assert [i["title"] for i in interviews] == ["General interview", *TITLES]  # newest first
    doc = migration_doc()
    for row, iv in zip(interviews[1:], doc["interviews"], strict=True):
        assert row["shared"] is True and row["tags"] == iv["tags"]
        assert row["interviewer_persona"] == iv["interviewer_persona"]
        assert row["rubric_id"] == seeded["rubric_id"] and row["rubric_title"] == RUBRIC_TITLE
        assert row["question_ids"] == [seeded["questions"][q["question"]] for q in iv["questions"]]
        assert row["question_count"] == len(iv["questions"]) and row["attempts"] == 0
    residency = client.get("/api/interviews?tag=residency", headers=h).json()
    assert [i["title"] for i in residency] == TITLES

    questions = client.get("/api/questions?limit=200", headers=h).json()
    assert len(questions) == 48 and all(q["shared"] for q in questions)
    rq = [q for q in questions if "residency" in q["tags"]]
    assert [q["question"] for q in rq] == [q["question"] for q in _questions(doc)]
    for row, q in zip(rq, _questions(doc), strict=True):
        assert row["tags"] == q["tags"] and row["key_points"] == q["key_points"]
        assert row["used_in"] == 0  # counts the caller's own interviews only
    pediatrics = client.get("/api/questions?tag=pediatrics", headers=h).json()
    assert len(pediatrics) == 5

    rubrics = client.get("/api/rubrics", headers=h).json()
    assert [(r["data"]["title"], r["shared"]) for r in rubrics] == [
        ("General interview", True),  # still first: the builder preselects the first starter
        (RUBRIC_TITLE, True),
    ]


def test_starting_a_residency_starter_snapshots_its_persona_and_rubric(
    client: TestClient,  # noqa: F811
    db: Db,  # noqa: F811
) -> None:
    seeded = _seed(db)
    fake.reset()
    h = bearer("new-user", name="Priya Shah")
    iid = seeded["interviews"][CORE]
    r = client.post("/api/sessions", json={"interview_id": iid}, headers=h)
    assert r.status_code == 201, r.text
    row = client.get(f"/api/sessions/{r.json()['id']}", headers=h).json()
    iv = migration_doc()["interviews"][0]
    snap = row["interview_snapshot"]
    assert snap["title"] == CORE and snap["tags"] == ["residency", "behavioural"]
    assert snap["interviewer_persona"] == iv["interviewer_persona"]
    assert snap["interviewer_persona"].startswith("Dr. Daniel Reyes, associate program director")
    fields = ("question", "key_points", "tags")
    assert [{k: q[k] for k in fields} for q in snap["questions"]] == iv["questions"]
    assert row["rubric_snapshot"] == migration_doc()["rubric"]
    assert row["interview_id"] == iid and row["status"] == "IN_PROGRESS"
    # The opening is written in the persona's voice: the whole persona, "Dr." included, is the
    # "Who you are" layer of the opening call (the fake LM's line is fixed text).
    opening = [c for c in fake.calls if c["schema"] == "OpeningOutput"]
    assert len(opening) == 1
    assert f"# Who you are\n{persona_text(iv['interviewer_persona'])}\n" in opening[0]["system"]
    assert row["opening"].endswith(iv["questions"][0]["question"])
    fake.reset()
