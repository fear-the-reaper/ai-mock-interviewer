"""AMI-37: the question / interview models, imports, the session snapshot and the Brain built from
it (no intro stage: the opening, then question 1; the spoken feedback stays)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from app.brain import Brain, State
from app.interview_model import (
    DEFAULT_CLOSING,
    DEFAULT_OPENING,
    InterviewIn,
    QuestionIn,
    bank_from_snapshot,
    build_snapshot,
    is_legacy_snapshot,
    normalize_tags,
    parse_import,
)
from app.models import load_rubric
from tests.fakes import lm as fake

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
MIGRATION = (
    Path(__file__).resolve().parents[1] / "supabase" / "migrations" / "0003_interview_builder.sql"
)


def test_tags_and_key_points_rules() -> None:
    assert normalize_tags([" System  Design ", "system design", "", "Leadership"]) == [
        "system design",
        "leadership",
    ]
    for bad in (["x" * 31], [f"t{i}" for i in range(11)], ["a,b"], ['"q"'], ["{x}"]):
        with pytest.raises(ValueError):
            normalize_tags(bad)
    q = QuestionIn(question="  A  b? ", key_points=[" k ", "", "  "], tags=["X"])
    assert (q.question, q.key_points, q.tags) == ("A b?", ["k"], ["x"])
    with pytest.raises(ValueError):
        InterviewIn(title="T", question_ids=[1, 1], rubric_id="r")


def test_import_accepts_a_list_or_an_old_bank() -> None:
    bank = json.loads((SAMPLES / "general-bank-v2.json").read_text())
    items = parse_import(bank)
    assert [i.question for i in items] == [q["text"] for q in bank["questions"]]
    assert parse_import({"questions": [{"question": "A?"}]})[0].question == "A?"
    with pytest.raises(ValueError, match="question 2"):
        parse_import([{"question": "A?"}, {"text": ""}])
    with pytest.raises(ValueError):
        parse_import({"title": "no questions"})


def _snapshot() -> dict:
    return build_snapshot(
        {"title": "Backend loop", "interviewer_persona": "Sam.", "tags": ["backend"]},
        [
            {
                "id": 7,
                "question": "Design a cache.",
                "key_points": ["TTL"],
                "tags": ["system design"],
            },
            {"id": 3, "question": "Tell me about a mistake.", "key_points": [], "tags": []},
        ],
    )


def test_snapshot_shape_and_bank() -> None:
    snap = _snapshot()
    assert snap == {
        "title": "Backend loop",
        "interviewer_persona": "Sam.",
        "tags": ["backend"],
        "questions": [
            {
                "id": "7",
                "question": "Design a cache.",
                "key_points": ["TTL"],
                "tags": ["system design"],
            },
            {"id": "3", "question": "Tell me about a mistake.", "key_points": [], "tags": []},
        ],
    }
    assert not is_legacy_snapshot(snap)
    bank = bank_from_snapshot(snap)
    assert (
        bank.intro is None and bank.greeting == DEFAULT_OPENING and bank.closing == DEFAULT_CLOSING
    )
    assert [q.id for q in bank.questions] == ["7", "3"] and bank.questions[0].tags == [
        "system design"
    ]
    assert bank_from_snapshot(snap, opening="Hello.", closing="Thanks.").greeting == "Hello."
    old = json.loads((SAMPLES / "general-bank-v2.json").read_text())
    assert is_legacy_snapshot(old) and bank_from_snapshot(old).intro is not None


async def test_brain_from_a_snapshot_opens_then_asks_question_one() -> None:
    fake.reset()
    brain = Brain(
        bank_from_snapshot(_snapshot()),
        load_rubric(SAMPLES / "general-rubric.json"),
        candidate_name="Sam Lee",
        feedback_stage=True,
    )
    assert brain.staged and not brain.has_intro and brain.stage == "questions"
    line = await brain.next_line(b"")
    assert line.kind == "opening" and brain.state == State.SESSION
    assert line.say.startswith("Hi, Sam, thanks for joining.")
    assert "I'll ask you two questions" in line.say and line.say.endswith("Design a cache.")


def test_migration_0003_steps() -> None:
    sql = MIGRATION.read_text()
    code = re.sub(r"[ \t]+", " ", re.sub(r"--[^\n]*", "", sql))
    for stmt in (
        "alter table public.interviews rename to sessions;",
        "alter table public.sessions rename column bank_snapshot to interview_snapshot;",
        "alter table public.interview_questions rename to session_questions;",
        "alter table public.session_questions rename column interview_id to session_id;",
        "alter table public.reports rename column interview_id to session_id;",
        "set constraints all immediate;",
        "alter table public.question_banks rename to question_banks_archive;",
        "revoke all on public.question_banks_archive from anon, authenticated;",
    ):
        assert stmt in code, stmt
    # the banks are archived (Manager review), never dropped, after the checked data move
    assert "drop table" not in code
    assert code.index("raise exception 'bank migration incomplete") < code.index(
        "rename to question_banks_archive;"
    )
    archive = code.split("rename to question_banks_archive;")[1].split(
        "alter table public.questions enable row level security;"
    )[0]
    assert archive.count("drop policy") == 5 and "create policy" not in archive
    assert code.count("deferrable initially deferred") == 2 and "restrict" not in code
    for table in ("questions", "interviews", "interview_items", "profiles"):
        assert f"alter table public.{table} enable row level security;" in code
    # questions 5, interviews 5, interview_items 4, sessions/session_questions/reports 3, profiles 3
    assert code.count("create policy") == 20
    assert "for delete" not in code.split("create table public.profiles")[1]  # no profile delete


def test_brain_greets_by_the_account_first_name() -> None:
    brain = Brain(
        bank_from_snapshot(_snapshot()),
        load_rubric(SAMPLES / "general-rubric.json"),
        candidate_name="Mary Ann Smith",
        candidate_first_name="Mary Ann",
        feedback_stage=True,
    )
    assert brain.profile.name == "Mary Ann" and brain.profile.name_source == "account"
    plain = Brain(
        bank_from_snapshot(_snapshot()),
        load_rubric(SAMPLES / "general-rubric.json"),
        candidate_name="Mary Ann Smith",
    )
    assert plain.profile.name == "Mary"


def test_migration_0004_merges_the_select_policies() -> None:
    """Supabase advisor: one permissive SELECT policy per table instead of owner + shared."""
    sql = (MIGRATION.parent / "0004_merge_select_policies.sql").read_text()
    code = re.sub(r"[ \t]+", " ", re.sub(r"--[^\n]*", "", sql))
    for table, name in (
        ("questions", "questions"),
        ("interviews", "interviews"),
        ("rubrics", "rubrics"),
    ):
        for old in ("owner select", "shared select", "select own or shared"):
            assert f'drop policy if exists "{name}: {old}" on public.{table};' in code
        assert (
            f'create policy "{name}: select own or shared" on public.{table}\n for select to '
            "authenticated\n using (owner_id is null or (select auth.uid()) = owner_id);"
        ) in code
    assert code.count("create policy") == 3 and "insert" not in code and "delete" not in code
