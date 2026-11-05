"""AMI-63: GET /api/questions accepts `limit` up to QUESTIONS_MAX_LIMIT (1000), so one call returns
the whole library: 245 starters (general, 0006 and 0007) plus the caller's own questions. Every
other list endpoint keeps MAX_LIMIT. Fake Supabase; no model calls."""

from __future__ import annotations

import time

from fastapi.testclient import TestClient

from app.db import MAX_LIMIT, Db
from app.routes.api import QUESTIONS_MAX_LIMIT
from tests.test_api import bearer, client, db  # noqa: F401  (fixtures)
from tests.test_img_question_bank import _seed_all


def _own(db: Db, n: int, user: str = "new-user") -> list[int]:  # noqa: F811
    ids = []
    for i in range(n):
        qid = db.c.next_id("questions")
        ids.append(qid)
        db.c.tables["questions"].append(
            {
                "id": qid,
                "owner_id": user,
                "question": f"My own question {i}?",
                "key_points": ["k"],
                "tags": ["mine"],
                "created_at": f"2026-11-0{1 + i % 5}T{i // 3600 % 24:02d}:{i // 60 % 60:02d}:"
                f"{i % 60:02d}+00:00",
                "updated_at": "2026-11-01T00:00:00+00:00",
            }
        )
    return ids


def test_the_limit_goes_to_1000_for_questions_only(client: TestClient, db: Db) -> None:  # noqa: F811
    assert QUESTIONS_MAX_LIMIT == 1000 and MAX_LIMIT == 200
    h = bearer()
    assert client.get("/api/questions?limit=1000", headers=h).status_code == 200
    r = client.get("/api/questions?limit=1001", headers=h)
    assert r.status_code == 422
    assert client.get("/api/questions?limit=0", headers=h).status_code == 422
    for path in ("/api/interviews", "/api/rubrics", "/api/sessions"):
        assert client.get(f"{path}?limit=200", headers=h).status_code == 200, path
        assert client.get(f"{path}?limit=201", headers=h).status_code == 422, path


def test_the_whole_library_comes_back_in_one_call(client: TestClient, db: Db) -> None:  # noqa: F811
    seeded = _seed_all(db)
    own = _own(db, 30)
    h = bearer("new-user")
    rows = client.get("/api/questions?limit=1000", headers=h).json()
    starters = [r for r in rows if r["shared"]]
    assert len(starters) == 245 and len(rows) == 275
    assert {r["id"] for r in rows if not r["shared"]} == set(own)
    oldest = list(seeded["img"]["questions"].values())[-1]  # the bank's last, the oldest starter
    assert rows[-1]["id"] == oldest
    # the default page is unchanged
    assert len(client.get("/api/questions", headers=h).json()) == 100


def test_used_in_counts_only_the_callers_interviews_over_the_whole_library(
    client: TestClient,  # noqa: F811
    db: Db,  # noqa: F811
) -> None:
    seeded = _seed_all(db)
    oldest = list(seeded["img"]["questions"].values())[-1]
    rubric = seeded["residency"]["rubric_id"]
    for user, title in (("new-user", "Mine"), ("new-user", "Mine too"), ("other-user", "Theirs")):
        body = {"title": title, "question_ids": [oldest], "rubric_id": rubric}
        assert client.post("/api/interviews", json=body, headers=bearer(user)).status_code == 201
    rows = client.get("/api/questions?limit=1000", headers=bearer("new-user")).json()
    used = {r["id"]: r["used_in"] for r in rows}
    assert used[oldest] == 2 and sum(used.values()) == 2  # other-user's interview not counted


def test_a_1000_row_response_is_fast(client: TestClient, db: Db) -> None:  # noqa: F811
    _seed_all(db)
    _own(db, 1000 - 245)
    h = bearer("new-user")
    client.get("/api/questions?limit=10", headers=h)  # warm the app and the token check
    timings = []
    for _ in range(3):
        t0 = time.perf_counter()
        r = client.get("/api/questions?limit=1000", headers=h)
        timings.append((time.perf_counter() - t0) * 1000)
        assert r.status_code == 200 and len(r.json()) == 1000
    size_kb = len(r.content) / 1024
    print(
        f"\nAMI-63 timing: GET /api/questions?limit=1000 → 1000 rows, {size_kb:.0f} KB, "
        f"{min(timings):.0f}-{max(timings):.0f} ms (fake DB)"
    )
    assert max(timings) < 2000
