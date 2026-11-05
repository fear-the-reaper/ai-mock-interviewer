"""AMI-64: interview types (docs/content/interview-types.md), applied by
supabase/migrations/0008_interview_types.sql. The migration runs twice on a local Postgres in
scripts/check_migrations.sh (with supabase/tests/50_checks_0008.sql); these tests check its
content against the document and the classification rule, and the API on the typed starters."""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from fastapi.testclient import TestClient

from app.db import Db
from app.interview_model import INTERVIEW_TYPES, InterviewIn, normalize_tags
from tests.img_bank_doc import migration_doc as migration_0007
from tests.img_bank_doc import seed_img_bank
from tests.interview_types_doc import MIGRATION, apply_interview_types, migration_doc, parse_doc
from tests.residency_doc import migration_doc as migration_0006
from tests.residency_doc import seed_residency
from tests.test_api import bearer, client, db  # noqa: F401  (fixtures)
from tests.v3_seed import seed_profile, seed_starters

# The IMG Residency Template (owner's scope change, 2026-11-05): exactly these four, in order.
TEMPLATE_TAG = "img-residency-template"
NEW = {
    "IMG Residency Template: PD interview": "pd-interview",
    "IMG Residency Template: resident interview": "resident-interview",
    "IMG Residency Template: faculty interview": "faculty-interview",
    "IMG Residency Template: chair interview": "chair-interview",
}
GENERAL_TITLE = "General interview"


def _starters() -> list[tuple[str, list[str]]]:
    """The 241 residency starter questions (0006 then 0007) with their tags before 0008."""
    d6, d7 = migration_0006(), migration_0007()
    out = [(q["question"], q["tags"]) for iv in d6["interviews"] for q in iv["questions"]]
    return out + [(q["question"], q["tags"]) for q in d7["questions"]]


def _starter_interviews() -> list[tuple[str, list[str]]]:
    """The 14 residency starter interviews with their question texts, before 0008."""
    d6, d7 = migration_0006(), migration_0007()
    out = [(iv["title"], [q["question"] for q in iv["questions"]]) for iv in d6["interviews"]]
    return out + [(iv["title"], list(iv["questions"])) for iv in d7["interviews"]]


def _norm(s: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", s.lower()).split())


# ---- the migration's content -------------------------------------------------------------------


def test_migration_applies_the_document_exactly() -> None:
    doc, sql = parse_doc(), migration_doc()
    keys = ("rubric_title", "question_types", "interview_types", "interviews", "ask_questions")
    assert sql == {k: doc[k] for k in keys}
    assert doc["types"] == list(INTERVIEW_TYPES)


def test_every_residency_starter_question_has_a_type_and_no_text_changes() -> None:
    doc = parse_doc()
    starters = _starters()
    assert len(starters) == 241
    typed = [q["question"] for q in doc["question_types"]]
    # every residency starter exactly once, by its unchanged text, in 0006-then-0007 order
    assert typed == [text for text, _ in starters]
    for q in doc["question_types"]:
        assert q["types"] and set(q["types"]) <= set(INTERVIEW_TYPES), q
        assert q["types"] == [t for t in INTERVIEW_TYPES if t in q["types"]]  # display order
    counts = Counter(t for q in doc["question_types"] for t in q["types"])
    assert dict(counts) == doc["type_counts"]
    assert counts == {
        "pd-interview": 130,
        "resident-interview": 87,
        "faculty-interview": 113,
        "chair-interview": 28,
    }


def test_the_documented_rule_reproduces_every_classification() -> None:
    """Types = the types of the question's theme tags (the doc's rule table) plus the types of
    every starter interview it belongs to, the three new ones included."""
    doc = parse_doc()
    theme: dict[str, set[str]] = {}
    for t, tags in doc["theme_types"].items():
        for tag in tags:
            theme.setdefault(tag, set()).add(t)
    iv_types = {i["title"]: i["types"] for i in doc["interview_types"]}
    member: dict[str, set[str]] = {}
    for title, texts in _starter_interviews():
        for text in texts:
            member.setdefault(text, set()).update(iv_types[title])
    for iv in doc["interviews"]:
        for text in iv["questions"]:
            member.setdefault(text, set()).add(NEW[iv["title"]])
    specialties = {"internal medicine", "family medicine", "pediatrics", "psychiatry"}
    no_type = {"residency", "img", *specialties}
    for text, tags in _starters():
        assert set(tags) <= set(theme) | no_type, (text, tags)
        expected = set().union(*(theme.get(t, set()) for t in tags)) | member.get(text, set())
        got = next(q["types"] for q in doc["question_types"] if q["question"] == text)
        assert set(got) == expected, text


def test_tags_stay_valid_after_appending_the_types() -> None:
    types = {q["question"]: q["types"] for q in parse_doc()["question_types"]}
    for text, tags in _starters():
        new = tags + [t for t in types[text] if t not in tags]
        assert normalize_tags(new) == new and len(new) <= 10


def test_every_residency_starter_interview_is_typed_by_its_persona() -> None:
    doc = parse_doc()
    assert [i["title"] for i in doc["interview_types"]] == [t for t, _ in _starter_interviews()]
    for iv in doc["interview_types"]:
        assert len(iv["types"]) == 1, iv
    by_title = {i["title"]: i["types"][0] for i in doc["interview_types"]}
    assert by_title["Residency: ethics and situational scenarios"] == "faculty-interview"
    assert Counter(by_title.values()) == {"pd-interview": 13, "faculty-interview": 1}
    assert GENERAL_TITLE not in by_title


def test_the_template_is_four_interviews_one_per_type_in_order() -> None:
    doc = parse_doc()
    starters = dict(_starters())
    theme: dict[str, set[str]] = {}
    for t, tags in doc["theme_types"].items():
        for tag in tags:
            theme.setdefault(tag, set()).add(t)
    assert [i["title"] for i in doc["interviews"]] == list(NEW)
    assert [NEW[i["title"]] for i in doc["interviews"]] == list(INTERVIEW_TYPES)
    for iv in doc["interviews"]:
        t = NEW[iv["title"]]
        assert iv["tags"] == ["residency", "img", TEMPLATE_TAG, t]
        assert len(iv["questions"]) == 6 and len(set(iv["questions"])) == 6
        for q in iv["questions"]:
            # from the residency bank, chosen by type: each has it by its theme tags alone
            assert t in set().union(*(theme.get(x, set()) for x in starters[q])), (t, q)
        InterviewIn(
            title=iv["title"],
            interviewer_persona=iv["interviewer_persona"],
            question_ids=list(range(1, 7)),
            rubric_id="r",
            tags=iv["tags"],
        )
    # the owner's approved chair list: one "future of healthcare" question, not three
    assert doc["interviews"][3]["questions"] == [
        "How do you see the delivery of healthcare changing over the next ten years?",
        "What will you do differently when you become an attending?",
        "Tell me about a time you led a team.",
        "Are you interested in academic medicine or clinical practice?",
        "What kind of legacy do you want to leave?",
        "What is the most pressing issue in healthcare today, and what would you do about it?",
    ]
    every = [q for iv in doc["interviews"] for q in iv["questions"]]
    assert len(set(every)) == 24  # no question twice in one interview day
    pd = doc["interviews"][0]["questions"]
    for essential in ("journey", "specialty", "program", "red flags", "Step 3", "questions"):
        assert any(essential in q for q in pd), essential
    personas = [i["interviewer_persona"] for i in doc["interviews"]]
    kapoor = migration_0007()["interviews"][0]["interviewer_persona"]
    assert kapoor.startswith("Dr. Anita Kapoor, program director")
    assert personas[0] == kapoor  # the AMI-62 PD
    assert personas[1].startswith("Dr. Samuel Okoye, a second-year resident")
    assert personas[2].startswith("Dr. Laura Chen, an attending physician")
    assert personas[3].startswith("Dr. Robert Hayes, chair of the department")
    assert all("Dr. Anita Kapoor's community residency program" in p for p in personas[1:])


def test_ask_questions_cover_the_sheet_without_ranking_questions() -> None:
    doc = parse_doc()
    ask = doc["ask_questions"]
    assert len(ask) == 66
    assert len({_norm(a["text"]) for a in ask}) == len(ask)
    for a in ask:
        assert 1 <= len(a["text"]) <= 500 and a["text"].strip() == a["text"]
        assert a["who"] and set(a["who"]) <= set(INTERVIEW_TYPES), a
        assert a["who"] == [t for t in INTERVIEW_TYPES if t in a["who"]]
        assert not re.search(r"\brank", a["text"], re.I), a  # NRMP: never ask about ranking
    # the sheet's 112 items (G1..G112), each merged into exactly one question, in sheet order
    sources = doc["ask_sources"]
    items = [int(g[1:]) for src in sources for g in src]
    assert sorted(items) == list(range(1, 113))
    firsts = [min(int(g[1:]) for g in src) for src in sources]
    assert firsts == sorted(firsts)
    assert Counter(w for a in ask for w in a["who"]) == {
        "pd-interview": 43,
        "resident-interview": 52,
        "faculty-interview": 9,
        "chair-interview": 2,
    }


def test_migration_is_idempotent_and_read_only_by_construction() -> None:
    sql = MIGRATION.read_text()
    for snippet in (
        "create table if not exists public.ask_questions",
        "alter table public.ask_questions enable row level security",
        'drop policy if exists "ask_questions: signed-in select"',
        "for select to authenticated using (true)",
        "revoke all on public.ask_questions from anon, authenticated",
        "grant select on public.ask_questions to authenticated",
        "where not t = any (q.tags)",
        "where not t = any (i.tags)",
        "select 1 from public.interviews x where x.owner_id is null and x.title = s.iv->>'title'",
        "on conflict do nothing",
        "on conflict (text) do nothing",
        "raise exception 'AMI-64 interview types incomplete",
    ):
        assert snippet in sql, snippet
    assert "delete from" not in sql.lower()
    assert "key_points" not in sql.split("$types$")[0] + sql.split("$types$")[2]


# ---- the API on the typed starters ---------------------------------------------------------------


def _seed_all(db: Db) -> dict[str, Any]:  # noqa: F811
    seed_profile(db, "new-user")
    general = seed_starters(db)
    residency = seed_residency(db)
    img = seed_img_bank(db, residency["rubric_id"])
    types = apply_interview_types(db, residency["rubric_id"])
    return {"general": general, "residency": residency, "img": img, "types": types}


def test_ask_questions_endpoint_lists_all_or_one_type(client: TestClient, db: Db) -> None:  # noqa: F811
    _seed_all(db)
    h = bearer("new-user")
    rows = client.get("/api/ask-questions", headers=h).json()
    doc = parse_doc()["ask_questions"]
    assert [{"text": r["text"], "who": r["who"]} for r in rows] == doc
    assert all(set(r) == {"id", "text", "who"} for r in rows)
    assert [r["id"] for r in rows] == sorted(r["id"] for r in rows)
    for t, n in (
        ("pd-interview", 43),
        ("resident-interview", 52),
        ("faculty-interview", 9),
        ("chair-interview", 2),
    ):
        got = client.get(f"/api/ask-questions?who={t}", headers=h).json()
        assert len(got) == n and all(t in r["who"] for r in got), t
    assert len(client.get("/api/ask-questions?who=", headers=h).json()) == 66
    chair = client.get("/api/ask-questions?who=chair-interview", headers=h).json()
    assert [r["text"] for r in chair] == [
        "What is your philosophy on research during residency?",
        "Do you believe research is essential to becoming a strong clinician?",
    ]


def test_ask_questions_endpoint_rejects_unknown_types_and_needs_sign_in(
    client: TestClient,  # noqa: F811
    db: Db,  # noqa: F811
) -> None:
    _seed_all(db)
    h = bearer("new-user")
    for bad in ("pd", "PD-Interview", "residency", "x" * 31):
        r = client.get(f"/api/ask-questions?who={bad}", headers=h)
        assert r.status_code == 422, bad
    assert client.get("/api/ask-questions").status_code == 401


def test_typed_starters_through_the_api(client: TestClient, db: Db) -> None:  # noqa: F811
    _seed_all(db)
    h = bearer("new-user")
    interviews = client.get("/api/interviews", headers=h).json()
    assert len(interviews) == 19 and interviews[0]["title"] == GENERAL_TITLE
    assert [i["title"] for i in interviews[-4:]] == list(NEW)  # together, in order, last
    for row in interviews[-4:]:
        assert row["question_count"] == 6 and row["rubric_title"] == "Residency interview"
    template = client.get(f"/api/interviews?tag={TEMPLATE_TAG}", headers=h).json()
    assert [i["title"] for i in template] == list(NEW)
    assert [[t for t in i["tags"] if t in INTERVIEW_TYPES] for i in template] == [
        [t] for t in INTERVIEW_TYPES
    ]
    general = interviews[0]
    assert not set(general["tags"]) & set(INTERVIEW_TYPES)
    for row in interviews[1:]:
        assert set(row["tags"]) & set(INTERVIEW_TYPES), row["title"]
    by_type = {
        t: [i["title"] for i in client.get(f"/api/interviews?tag={t}", headers=h).json()]
        for t in INTERVIEW_TYPES
    }
    assert len(by_type["pd-interview"]) == 14
    assert by_type["pd-interview"][-1] == "IMG Residency Template: PD interview"
    assert by_type["resident-interview"] == ["IMG Residency Template: resident interview"]
    assert by_type["faculty-interview"] == [
        "Residency: ethics and situational scenarios",
        "IMG Residency Template: faculty interview",
    ]
    assert by_type["chair-interview"] == ["IMG Residency Template: chair interview"]
    library = client.get("/api/questions?limit=1000", headers=h).json()
    assert len(library) == 245
    for q in library:
        typed = set(q["tags"]) & set(INTERVIEW_TYPES)
        assert bool(typed) == ("residency" in q["tags"]), q["question"]
    chair = client.get("/api/questions?tag=chair-interview&limit=1000", headers=h).json()
    assert len(chair) == 28
    detail = client.get(f"/api/interviews/{interviews[-1]['id']}", headers=h).json()
    assert all("chair-interview" in q["tags"] for q in detail["questions"])
