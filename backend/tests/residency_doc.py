"""AMI-46: read docs/content/residency-starters.md (owner-approved 2026-10-27) into the shape that
migration 0006 seeds, so the tests can check the migration against the document and seed the fake
Supabase with exactly that content."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "content" / "residency-starters.md"
MIGRATION = ROOT / "backend" / "supabase" / "migrations" / "0006_residency_starters.sql"
RUBRIC_TITLE = "Residency interview"


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _rows(lines: list[str]) -> list[list[str]]:
    """The body rows of the first markdown table in `lines` (header and separator skipped)."""
    table = [ln for ln in lines if ln.startswith("|")]
    return [_cells(ln) for ln in table[2:]]


def _tags(text: str) -> list[str]:
    return [t.strip() for t in text.split(",") if t.strip()]


def parse_doc(path: Path = DOC) -> dict[str, Any]:
    """{"rubric": {title, criteria:[{id, name, weight, description}]},
    "interviews": [{title, interviewer_persona, tags, questions:[{question, tags, key_points}]}]}"""
    text = path.read_text()
    sections = re.split(r"^(#{2,3} .*)$", text, flags=re.M)
    rubric: dict[str, Any] | None = None
    interviews: list[dict[str, Any]] = []
    for head, body in zip(sections[1::2], sections[2::2], strict=True):
        lines = body.splitlines()
        if head.startswith("## Rubric: "):
            rubric = {
                "title": head.removeprefix("## Rubric: ").strip(),
                "criteria": [
                    {"id": cid.strip("`"), "name": name, "weight": int(weight), "description": d}
                    for cid, name, weight, d in _rows(lines)
                ],
            }
        elif m := re.match(r"^### \d+\. (.+)$", head):
            fields = dict(re.findall(r"^- \*\*(\w+):\*\* (.+)$", body, flags=re.M))
            interviews.append(
                {
                    "title": m.group(1).strip(),
                    "interviewer_persona": fields["Persona"].strip(),
                    "tags": _tags(fields["Tags"]),
                    "questions": [
                        {
                            "question": question,
                            "tags": _tags(tags),
                            "key_points": [p.strip() for p in points.split(" · ")],
                        }
                        for _n, question, tags, points in _rows(lines)
                    ],
                }
            )
    assert rubric is not None, "no rubric section"
    return {"rubric": rubric, "interviews": interviews}


def migration_doc(path: Path = MIGRATION) -> dict[str, Any]:
    """The content 0006 inserts: its one `$residency$…$residency$` jsonb literal."""
    m = re.search(r"\$residency\$(.*?)\$residency\$", path.read_text(), re.S)
    assert m, "no $residency$ literal in the migration"
    data: dict[str, Any] = json.loads(m.group(1))
    return data


def seed_residency(db: Any, before: str = "2026-10-24T00:00:00+00:00") -> dict[str, Any]:
    """Put what 0006 inserts into a FakeSupabase: the rubric, the questions and the interviews,
    one second apart just before `before` (the General starters' time in tests/v3_seed.py), in
    the migration's order. Returns {"rubric_id", "interviews": {title: id},
    "questions": {text: id}}."""
    fake = db.c
    doc = migration_doc()
    t0 = datetime.fromisoformat(before)

    def at(n: int) -> str:
        return (t0 - timedelta(seconds=n)).isoformat()

    rubric_id = str(uuid4())
    fake.tables.setdefault("rubrics", []).append(
        {"id": rubric_id, "owner_id": None, "data": doc["rubric"], "created_at": at(1)}
    )
    qids: dict[str, int] = {}
    n = 0
    for iv in doc["interviews"]:
        for q in iv["questions"]:
            n += 1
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
            {"interview_id": iid, "position": p, "question_id": qids[q["question"]]}
            for p, q in enumerate(iv["questions"], 1)
        )
    return {"rubric_id": rubric_id, "interviews": iids, "questions": qids}
