"""AMI-64: read docs/content/interview-types.md (interview types, the IMG Residency Template and
the questions to ask) into the shape that migration 0008 applies, so the tests can check the
migration against the document and apply exactly that content to the fake Supabase."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from tests.img_bank_doc import RUBRIC_TITLE, _part, _tables, _tags
from tests.residency_doc import ROOT

DOC = ROOT / "docs" / "content" / "interview-types.md"
MIGRATION = ROOT / "backend" / "supabase" / "migrations" / "0008_interview_types.sql"


def parse_doc(path: Path = DOC) -> dict[str, Any]:
    """{"rubric_title", "question_types": [{question, types}], "interview_types": [{title, types}],
    "interviews": [{title, interviewer_persona, tags, questions: [text]}] (the template, in order),
    "ask_questions": [{text, who}], "ask_sources": [[item]], "theme_types": {type: [tag]},
    "type_counts": {type: n}}"""
    text = path.read_text()
    [type_rows] = _tables(_part(text, "## The interview types", "## How").splitlines())
    rule = _part(text, "## How the starter questions", "## The starter interviews")
    [theme_rows, count_rows] = _tables([ln.strip() for ln in rule.splitlines()])
    starter = _part(text, "## The starter interviews", "## The IMG Residency Template")
    [iv_rows] = _tables(starter.splitlines())
    interviews: list[dict[str, Any]] = []
    template = _part(text, "## The IMG Residency Template", "## Questions to ask")
    blocks = re.split(r"^### ", template, flags=re.M)
    for block in blocks[1:]:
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
    ask = _part(text, "## Questions to ask", "## Classification")
    [ask_rows] = _tables(ask.splitlines())
    [q_rows] = _tables(_part(text, "## Classification", None).splitlines())
    return {
        "rubric_title": RUBRIC_TITLE,
        "types": [r[0].strip("`") for r in type_rows],
        "question_types": [{"question": q, "types": _tags(t)} for q, t in q_rows],
        "interview_types": [
            {"title": title, "types": _tags(t)}
            for title, t, _role in iv_rows
            if not title.endswith(" (new, template)")
        ],
        "interviews": interviews,
        "ask_questions": [{"text": q, "who": _tags(w)} for _n, q, w, _src in ask_rows],
        "ask_sources": [_tags(src) for *_rest, src in ask_rows],
        "theme_types": {r[0].strip("`"): [t.strip("`") for t in _tags(r[1])] for r in theme_rows},
        "type_counts": {r[0].strip("`"): int(r[1]) for r in count_rows},
    }


def migration_doc(path: Path = MIGRATION) -> dict[str, Any]:
    """The content 0008 applies: its one `$types$…$types$` jsonb literal."""
    m = re.search(r"\$types\$(.*?)\$types\$", path.read_text(), re.S)
    assert m, "no $types$ literal in the migration"
    data: dict[str, Any] = json.loads(m.group(1))
    return data


def apply_interview_types(
    db: Any, rubric_id: str, before: str = "2026-10-22T00:00:00+00:00"
) -> dict[str, Any]:
    """Do to a FakeSupabase what 0008 does, after tests/residency_doc.seed_residency and
    tests/img_bank_doc.seed_img_bank: append the type tags to the residency starters (found by
    text and title), add the template's four interviews one second apart before `before` (older
    than every other starter, newest first in template order) on `rubric_id`, and fill
    ask_questions. Returns {"interviews": {title: id}}."""
    fake = db.c
    doc = migration_doc()
    by_text = {q["question"]: q for q in fake.tables["questions"] if q["owner_id"] is None}
    by_title = {i["title"]: i for i in fake.tables["interviews"] if i["owner_id"] is None}
    for item, rows, key in (
        (doc["question_types"], by_text, "question"),
        (doc["interview_types"], by_title, "title"),
    ):
        for entry in item:
            row = rows[entry[key]]
            row["tags"] = row["tags"] + [t for t in entry["types"] if t not in row["tags"]]
    t0 = datetime.fromisoformat(before)
    iids: dict[str, int] = {}
    for n, iv in enumerate(doc["interviews"], 1):
        iid = fake.next_id("interviews")
        iids[iv["title"]] = iid
        at = (t0 - timedelta(seconds=n)).isoformat()
        fake.tables["interviews"].append(
            {
                "id": iid,
                "owner_id": None,
                "title": iv["title"],
                "interviewer_persona": iv["interviewer_persona"],
                "rubric_id": rubric_id,
                "tags": list(iv["tags"]),
                "created_at": at,
                "updated_at": at,
            }
        )
        fake.tables["interview_items"].extend(
            {"interview_id": iid, "position": p, "question_id": by_text[text]["id"]}
            for p, text in enumerate(iv["questions"], 1)
        )
    fake.tables.setdefault("ask_questions", []).extend(
        {"id": fake.next_id("ask_questions"), "text": a["text"], "who": list(a["who"])}
        for a in doc["ask_questions"]
    )
    return {"interviews": iids}
