"""Seed a FakeSupabase with what migration 0003 leaves on a project: the starter rubric, the four
starter questions (tagged behavioural) and the starter interview "General interview"."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.db import Db
from app.starters import STARTER_RUBRIC_ID

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
STARTER_PERSONA = (
    "Maya, a warm but direct hiring manager at a mid-size software company. Speaks plainly, "
    "keeps answers moving, never lectures."
)
RUBRIC: dict[str, Any] = {
    "title": "R",
    "criteria": [
        {"id": "depth", "name": "Depth", "weight": 2, "description": "d"},
        {"id": "clarity", "name": "Clarity", "weight": 1, "description": "c"},
    ],
}


def seed_starters(db: Db) -> dict[str, Any]:
    """Returns {"rubric_id", "question_ids", "interview_id"} of the starter rows."""
    fake = db.c
    bank = json.loads((SAMPLES / "general-bank-v2.json").read_text())
    rubric = json.loads((SAMPLES / "general-rubric.json").read_text())
    when = "2026-10-24T00:00:00+00:00"
    fake.tables.setdefault("rubrics", []).append(
        {"id": STARTER_RUBRIC_ID, "owner_id": None, "data": rubric, "created_at": when}
    )
    qids = []
    for q in bank["questions"]:
        qid = fake.next_id("questions")
        qids.append(qid)
        fake.tables.setdefault("questions", []).append(
            {
                "id": qid,
                "owner_id": None,
                "question": q["text"],
                "key_points": q["key_points"],
                "tags": ["behavioural"],
                "created_at": when,
                "updated_at": when,
            }
        )
    iid = fake.next_id("interviews")
    fake.tables.setdefault("interviews", []).append(
        {
            "id": iid,
            "owner_id": None,
            "title": "General interview",
            "interviewer_persona": STARTER_PERSONA,
            "rubric_id": STARTER_RUBRIC_ID,
            "tags": ["behavioural", "general"],
            "created_at": when,
            "updated_at": when,
        }
    )
    fake.tables.setdefault("interview_items", []).extend(
        {"interview_id": iid, "position": i, "question_id": q} for i, q in enumerate(qids, 1)
    )
    return {"rubric_id": STARTER_RUBRIC_ID, "question_ids": qids, "interview_id": iid}


def seed_profile(db: Db, user: str, first: str = "Test") -> None:
    """AMI-36: the profile row the app writes after sign-up."""
    db.c.tables.setdefault("profiles", []).append(
        {
            "id": user,
            "first_name": first,
            "last_name": "User",
            "date_of_birth": "1990-05-01",
            "country": "GB",
        }
    )


def snapshot(title: str = "T", n: int = 1) -> dict[str, Any]:
    """A session's interview snapshot (AMI-37 shape)."""
    return {
        "title": title,
        "interviewer_persona": "",
        "tags": [],
        "questions": [
            {"id": str(i), "question": f"Question {i}?", "key_points": ["k"], "tags": []}
            for i in range(1, n + 1)
        ],
    }
