"""AMI-62: read docs/content/img-question-bank.md (the curated IMG question bank) into the shape
that migration 0007 seeds, so the tests can check the migration against the document and seed the
fake Supabase with exactly that content."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from tests.residency_doc import ROOT
from tests.residency_doc import migration_doc as migration_0006

DOC = ROOT / "docs" / "content" / "img-question-bank.md"
MIGRATION = ROOT / "backend" / "supabase" / "migrations" / "0007_img_question_bank.sql"
RUBRIC_TITLE = "Residency interview"


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _tables(lines: list[str]) -> list[list[list[str]]]:
    """Every markdown table in `lines`, as body rows (header and separator skipped)."""
    tables: list[list[list[str]]] = []
    current: list[str] = []
    for ln in [*lines, ""]:
        if ln.startswith("|"):
            current.append(ln)
        elif current:
            tables.append([_cells(x) for x in current[2:]])
            current = []
    return tables


def _tags(text: str) -> list[str]:
    return [t.strip() for t in text.split(",") if t.strip()]


def _part(text: str, start: str, end: str | None) -> str:
    i = text.index(start)
    j = text.index(end, i) if end else len(text)
    return text[i:j]


def parse_doc(path: Path = DOC) -> dict[str, Any]:
    """{"rubric_title", "questions": [{question, tags, key_points}] in bank order,
    "interviews": [{title, interviewer_persona, tags, questions: [text]}], "themes": [tag],
    "kept": int, "excluded": [{source, question, reason}]}"""
    text = path.read_text()
    themes = [
        row[0].strip("`")
        for row in _tables(_part(text, "## Theme tags", "## Interviews").splitlines())[0]
    ]
    interviews: list[dict[str, Any]] = []
    for block in re.split(r"^### ", _part(text, "## Interviews", "## Question bank"), flags=re.M)[
        1:
    ]:
        head, _, body = block.partition("\n")
        fields = dict(re.findall(r"^- \*\*(\w+):\*\* (.+)$", body, flags=re.M))
        [rows] = _tables(body.splitlines())
        interviews.append(
            {
                "title": re.sub(r"^\d+\.\s*", "", head).strip(),
                "interviewer_persona": fields["Persona"].strip(),
                "tags": _tags(fields["Tags"]),
                "questions": [r[1] for r in rows],
            }
        )
    questions = [
        {"question": q, "tags": _tags(tags), "key_points": [p.strip() for p in kps.split(" · ")]}
        for table in _tables(_part(text, "## Question bank", "## Merged").splitlines())
        for _n, q, tags, kps, _src in table
    ]
    kept = int(re.search(r"\*\*Kept: questions in this bank\*\* \| \*\*(\d+)\*\*", text)[1])  # type: ignore[index]
    [excluded_rows] = _tables(_part(text, "## Excluded", None).splitlines())
    return {
        "rubric_title": RUBRIC_TITLE,
        "questions": questions,
        "interviews": interviews,
        "themes": themes,
        "kept": kept,
        "excluded": [{"source": s, "question": q, "reason": r} for s, q, r in excluded_rows],
    }


def migration_doc(path: Path = MIGRATION) -> dict[str, Any]:
    """The content 0007 inserts: its one `$imgbank$…$imgbank$` jsonb literal."""
    m = re.search(r"\$imgbank\$(.*?)\$imgbank\$", path.read_text(), re.S)
    assert m, "no $imgbank$ literal in the migration"
    data: dict[str, Any] = json.loads(m.group(1))
    return data


def existing_starter_texts() -> list[str]:
    """The 44 residency starters (0006) and the 4 general starters (0002/0003)."""
    from tests.v3_seed import SAMPLES

    general = json.loads((SAMPLES / "general-bank-v2.json").read_text())["questions"]
    return [q["question"] for iv in migration_0006()["interviews"] for q in iv["questions"]] + [
        q["text"] for q in general
    ]


def seed_img_bank(db: Any, rubric_id: str, before: str = "2026-10-23T00:00:00+00:00") -> dict:
    """Put what 0007 inserts into a FakeSupabase, one second apart before `before` (older than
    the 0006 starters seeded by tests/residency_doc.seed_residency), on `rubric_id`.
    Returns {"interviews": {title: id}, "questions": {text: id}}."""
    fake = db.c
    doc = migration_doc()
    t0 = datetime.fromisoformat(before)

    def at(n: int) -> str:
        return (t0 - timedelta(seconds=n)).isoformat()

    qids: dict[str, int] = {}
    for n, q in enumerate(doc["questions"], 1):
        qid = fake.next_id("questions")
        qids[q["question"]] = qid
        fake.tables.setdefault("questions", []).append(
            {
                "id": qid,
                "owner_id": None,
                "question": q["question"],
                "key_points": list(q["key_points"]),
                "tags": list(q["tags"]),
                "created_at": at(n),
                "updated_at": at(n),
            }
        )
    iids: dict[str, int] = {}
    for n, iv in enumerate(doc["interviews"], 1):
        iid = fake.next_id("interviews")
        iids[iv["title"]] = iid
        fake.tables.setdefault("interviews", []).append(
            {
                "id": iid,
                "owner_id": None,
                "title": iv["title"],
                "interviewer_persona": iv["interviewer_persona"],
                "rubric_id": rubric_id,
                "tags": list(iv["tags"]),
                "created_at": at(n),
                "updated_at": at(n),
            }
        )
        fake.tables.setdefault("interview_items", []).extend(
            {"interview_id": iid, "position": p, "question_id": qids[text]}
            for p, text in enumerate(iv["questions"], 1)
        )
    return {"interviews": iids, "questions": qids}
