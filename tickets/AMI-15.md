Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md

# AMI-15: Supabase migration, RLS policies, `db.py` (3 pts, blocked by: AMI-01)

**Agent:** database-optimizer · **Wave:** 2 · **Risk:** Low

## Summary

The five tables from the overview's "Data model" as a SQL migration, verbatim, plus row-level security so users can read only their own interviews, questions and reports (and own their banks and rubrics). The backend writes with the **service key** (bypasses RLS) at the three write points: interview start, each graded question, interview end. `app/db.py` wraps `supabase-py`'s async client in a small `Db` class that the REST routes (AMI-16), the WebSocket route (AMI-11) and the persistence hooks (AMI-14/16) use. Tests run against an in-memory fake of the supabase query builder, no network.

## Implementation Steps

1. **Migration** — `backend/supabase/migrations/0001_init.sql`

   ```sql
   -- Tables: verbatim from the architecture document, "Data model".
   create table question_banks (
     id          uuid primary key default gen_random_uuid(),
     owner_id    uuid references auth.users,
     data        jsonb not null,          -- bank JSON, validated
     created_at  timestamptz not null default now()
   );

   create table rubrics (
     id          uuid primary key default gen_random_uuid(),
     owner_id    uuid references auth.users,
     data        jsonb not null,          -- rubric JSON, validated
     created_at  timestamptz not null default now()
   );

   create table interviews (
     id               uuid primary key default gen_random_uuid(),
     user_id          uuid not null references auth.users,
     bank_snapshot    jsonb not null,
     rubric_snapshot  jsonb not null,     -- includes step-2 edits
     status           text not null,      -- IN_PROGRESS | ANALYZING | COMPLETE | CANCELLED | ABORTED | FAILED
     started_at       timestamptz not null default now(),
     ended_at         timestamptz
   );

   create table interview_questions (
     interview_id  uuid not null references interviews on delete cascade,
     position      int  not null,
     question_id   text not null,         -- id in bank_snapshot
     asked_text    text not null,         -- from Live's output transcript
     followups     jsonb not null default '[]',
     result        jsonb,                 -- grading JSON (section 8)
     score         numeric(4,2),          -- computed by the backend
     metrics       jsonb,                 -- delivery metrics
     status        text not null,         -- graded | no_answer | ungraded
     prompt_version text,                 -- grading prompt used, for regrade comparisons
     primary key (interview_id, position)
   );

   create table reports (
     interview_id   uuid primary key references interviews on delete cascade,
     overall_score  numeric(4,2),
     criteria       jsonb not null,       -- per-criterion averages
     analysis       jsonb not null,       -- final analysis text fields
     prompt_version text not null,
     created_at     timestamptz not null default now()
   );

   -- Constraints and indexes (additions; see DECISIONS.md)
   alter table interviews add constraint interviews_status_check
     check (status in ('IN_PROGRESS','ANALYZING','COMPLETE','CANCELLED','ABORTED','FAILED'));
   alter table interview_questions add constraint interview_questions_status_check
     check (status in ('graded','no_answer','ungraded'));
   create index question_banks_owner_idx on question_banks (owner_id);
   create index rubrics_owner_idx on rubrics (owner_id);
   create index interviews_user_idx on interviews (user_id, started_at desc);

   -- Row-level security. The backend uses the service role, which bypasses RLS.
   alter table question_banks       enable row level security;
   alter table rubrics              enable row level security;
   alter table interviews           enable row level security;
   alter table interview_questions  enable row level security;
   alter table reports              enable row level security;

   create policy "banks: owner full access" on question_banks
     for all to authenticated
     using (owner_id = auth.uid()) with check (owner_id = auth.uid());

   create policy "rubrics: owner full access" on rubrics
     for all to authenticated
     using (owner_id = auth.uid()) with check (owner_id = auth.uid());

   create policy "interviews: owner read" on interviews
     for select to authenticated
     using (user_id = auth.uid());

   create policy "interview_questions: via interview" on interview_questions
     for select to authenticated
     using (exists (select 1 from interviews i where i.id = interview_id and i.user_id = auth.uid()));

   create policy "reports: via interview" on reports
     for select to authenticated
     using (exists (select 1 from interviews i where i.id = interview_id and i.user_id = auth.uid()));
   ```

   Users get no insert/update on interviews, questions or reports: only the backend writes them. Note the two check constraints and three indexes in `DECISIONS.md` as additions the document did not specify.

2. **Apply it** — document in README: `supabase db push` (CLI) or paste into the SQL editor. Add `make db-migrate` that runs `supabase db push --db-url "$SUPABASE_DB_URL"` (optional var; not required at runtime).

3. **`Db` wrapper** — `backend/app/db.py`

   ```python
   from __future__ import annotations

   from datetime import datetime, timezone
   from functools import lru_cache
   from typing import Any

   from supabase import AsyncClient, create_async_client

   from app.config import get_settings
   from app.models import QuestionResult, Report

   Row = dict[str, Any]


   class Db:
       """Thin async wrapper. Every method returns plain dict rows; models are applied by callers."""

       def __init__(self, client: Any) -> None:       # Any: real AsyncClient or the test fake
           self.c = client

       # ---- banks / rubrics -------------------------------------------------------
       async def list_banks(self, owner_id: str) -> list[Row]:
           return await self._list("question_banks", owner_id)

       async def get_bank(self, bank_id: str, owner_id: str) -> Row | None:
           return await self._get_owned("question_banks", bank_id, owner_id)

       async def insert_bank(self, owner_id: str, data: dict[str, Any]) -> Row:
           return await self._insert("question_banks", {"owner_id": owner_id, "data": data})

       async def delete_bank(self, bank_id: str, owner_id: str) -> bool:
           return await self._delete_owned("question_banks", bank_id, owner_id)

       async def list_rubrics(self, owner_id: str) -> list[Row]:
           return await self._list("rubrics", owner_id)

       async def get_rubric(self, rubric_id: str, owner_id: str) -> Row | None:
           return await self._get_owned("rubrics", rubric_id, owner_id)

       async def insert_rubric(self, owner_id: str, data: dict[str, Any]) -> Row:
           return await self._insert("rubrics", {"owner_id": owner_id, "data": data})

       async def delete_rubric(self, rubric_id: str, owner_id: str) -> bool:
           return await self._delete_owned("rubrics", rubric_id, owner_id)

       # ---- interviews (write point 1: start) -------------------------------------
       async def insert_interview(self, user_id: str, bank_snapshot: dict[str, Any],
                                  rubric_snapshot: dict[str, Any]) -> Row:
           return await self._insert("interviews", {
               "user_id": user_id, "bank_snapshot": bank_snapshot,
               "rubric_snapshot": rubric_snapshot, "status": "IN_PROGRESS"})

       async def get_interview(self, interview_id: str) -> Row | None:
           r = await self.c.table("interviews").select("*").eq("id", interview_id).execute()
           return r.data[0] if r.data else None

       async def list_interviews(self, user_id: str) -> list[Row]:
           r = (await self.c.table("interviews").select("id,status,started_at,ended_at,bank_snapshot")
                .eq("user_id", user_id).order("started_at", desc=True).execute())
           return r.data

       async def set_status(self, interview_id: str, status: str, *, ended: bool = False) -> None:
           values: dict[str, Any] = {"status": status}
           if ended:
               values["ended_at"] = datetime.now(timezone.utc).isoformat()
           await self.c.table("interviews").update(values).eq("id", interview_id).execute()

       # ---- questions (write point 2: each graded question) -----------------------
       async def upsert_question(self, interview_id: str, q: QuestionResult) -> None:
           row = {"interview_id": interview_id, **q.model_dump(mode="json")}
           await self.c.table("interview_questions").upsert(row, on_conflict="interview_id,position").execute()

       async def list_questions(self, interview_id: str) -> list[Row]:
           r = (await self.c.table("interview_questions").select("*")
                .eq("interview_id", interview_id).order("position").execute())
           return r.data

       # ---- report (write point 3: end) -------------------------------------------
       async def insert_report(self, report: Report) -> None:
           row = {"interview_id": report.interview_id, "overall_score": report.overall_score,
                  "criteria": report.criteria, "analysis": report.analysis.model_dump(mode="json"),
                  "prompt_version": report.prompt_version}
           await self.c.table("reports").upsert(row, on_conflict="interview_id").execute()

       async def get_report(self, interview_id: str) -> Row | None:
           r = await self.c.table("reports").select("*").eq("interview_id", interview_id).execute()
           return r.data[0] if r.data else None

       # ---- helpers ---------------------------------------------------------------
       async def _list(self, table: str, owner_id: str) -> list[Row]:
           r = (await self.c.table(table).select("id,data,created_at").eq("owner_id", owner_id)
                .order("created_at", desc=True).execute())
           return r.data

       async def _get_owned(self, table: str, row_id: str, owner_id: str) -> Row | None:
           r = await self.c.table(table).select("*").eq("id", row_id).eq("owner_id", owner_id).execute()
           return r.data[0] if r.data else None

       async def _insert(self, table: str, row: Row) -> Row:
           r = await self.c.table(table).insert(row).execute()
           return r.data[0]

       async def _delete_owned(self, table: str, row_id: str, owner_id: str) -> bool:
           r = await self.c.table(table).delete().eq("id", row_id).eq("owner_id", owner_id).execute()
           return bool(r.data)


   _client: AsyncClient | None = None


   async def get_db() -> Db:
       """FastAPI dependency. One client per process; tests override this dependency."""
       global _client
       if _client is None:
           s = get_settings()
           _client = await create_async_client(s.SUPABASE_URL, s.SUPABASE_SERVICE_KEY)
       return Db(_client)
   ```

4. **Fake supabase client for tests** — `backend/tests/fakes/supabase.py`

   ```python
   from __future__ import annotations

   import copy
   import uuid
   from datetime import datetime, timezone
   from types import SimpleNamespace
   from typing import Any

   Row = dict[str, Any]


   class _Query:
       def __init__(self, rows: list[Row], table: str) -> None:
           self.rows, self.table = rows, table
           self.op = "select"
           self.payload: Any = None
           self.conflict: list[str] = ["id"]
           self.filters: list[tuple[str, Any]] = []
           self.ordering: tuple[str, bool] | None = None

       def select(self, cols: str = "*") -> "_Query":
           self.op, self.payload = "select", cols
           return self

       def insert(self, row: Row | list[Row]) -> "_Query":
           self.op, self.payload = "insert", row
           return self

       def upsert(self, row: Row, on_conflict: str | None = None) -> "_Query":
           self.op, self.payload = "upsert", row
           if on_conflict:
               self.conflict = on_conflict.split(",")
           return self

       def update(self, values: Row) -> "_Query":
           self.op, self.payload = "update", values
           return self

       def delete(self) -> "_Query":
           self.op = "delete"
           return self

       def eq(self, col: str, val: Any) -> "_Query":
           self.filters.append((col, val))
           return self

       def order(self, col: str, desc: bool = False) -> "_Query":
           self.ordering = (col, desc)
           return self

       def _match(self, r: Row) -> bool:
           return all(r.get(c) == v for c, v in self.filters)

       async def execute(self) -> SimpleNamespace:
           if self.op == "select":
               out = [copy.deepcopy(r) for r in self.rows if self._match(r)]
               if self.ordering:
                   col, desc = self.ordering
                   out.sort(key=lambda r: r.get(col), reverse=desc)
               if self.payload != "*":
                   cols = [c.strip() for c in self.payload.split(",")]
                   out = [{c: r.get(c) for c in cols} for r in out]
               return SimpleNamespace(data=out)
           if self.op == "insert":
               rows = self.payload if isinstance(self.payload, list) else [self.payload]
               added = []
               for r in rows:
                   r = {**r}
                   r.setdefault("id", str(uuid.uuid4()))
                   r.setdefault("created_at", datetime.now(timezone.utc).isoformat())
                   if self.table == "interviews":
                       r.setdefault("started_at", r["created_at"])
                       r.setdefault("ended_at", None)
                   self.rows.append(r)
                   added.append(copy.deepcopy(r))
               return SimpleNamespace(data=added)
           if self.op == "upsert":
               r = {**self.payload}
               for existing in self.rows:
                   if all(existing.get(k) == r.get(k) for k in self.conflict):
                       existing.update(r)
                       return SimpleNamespace(data=[copy.deepcopy(existing)])
               r.setdefault("created_at", datetime.now(timezone.utc).isoformat())
               self.rows.append(r)
               return SimpleNamespace(data=[copy.deepcopy(r)])
           if self.op == "update":
               hit = [r for r in self.rows if self._match(r)]
               for r in hit:
                   r.update(self.payload)
               return SimpleNamespace(data=[copy.deepcopy(r) for r in hit])
           if self.op == "delete":
               hit = [r for r in self.rows if self._match(r)]
               self.rows[:] = [r for r in self.rows if not self._match(r)]
               return SimpleNamespace(data=hit)
           raise AssertionError(self.op)


   class FakeSupabase:
       def __init__(self) -> None:
           self.tables: dict[str, list[Row]] = {}

       def table(self, name: str) -> _Query:
           return _Query(self.tables.setdefault(name, []), name)
   ```

## Files to Modify

| File | Action | Description |
|------|--------|-------------|
| `backend/supabase/migrations/0001_init.sql` | Create | Tables, constraints, indexes, RLS |
| `backend/app/db.py` | Create | `Db`, `get_db` |
| `backend/pyproject.toml` | Modify | `supabase>=2.4` |
| `backend/tests/fakes/supabase.py` | Create | In-memory query-builder fake |
| `backend/tests/test_db.py` | Create | `Db` tests |
| `backend/tests/test_migration.py` | Create | SQL sanity checks |
| `Makefile` | Modify | `make db-migrate` |
| `README.md` | Modify | How to apply the migration |
| `DECISIONS.md` | Modify | Check constraints + indexes added; service role writes |

## Tests

### File: `backend/tests/test_migration.py`

```python
import re
from pathlib import Path

SQL = Path(__file__).resolve().parents[1] / "supabase" / "migrations" / "0001_init.sql"


def test_migration_has_five_tables_with_rls_and_policies() -> None:
    sql = SQL.read_text()
    for t in ("question_banks", "rubrics", "interviews", "interview_questions", "reports"):
        assert re.search(rf"create table {t} \(", sql), t
        assert f"alter table {t}" in sql and "enable row level security" in sql
    assert sql.count("create policy") == 5
    assert "primary key (interview_id, position)" in sql
    assert "references interviews on delete cascade" in sql
    assert "'IN_PROGRESS','ANALYZING','COMPLETE','CANCELLED','ABORTED','FAILED'" in sql
    # no user-side write policies on backend-owned tables
    for t in ("interviews", "interview_questions", "reports"):
        assert f"on {t}\n  for select to authenticated" in sql, t
        assert f"on {t}\n  for all" not in sql, t
```

### File: `backend/tests/test_db.py`

```python
from typing import Any

import pytest

from app.db import Db
from app.models import AnalysisOutput, CriterionScore, GradeOutput, QuestionResult, Report
from tests.fakes.supabase import FakeSupabase

BANK: dict[str, Any] = {"title": "T", "greeting": "Hi.", "closing": "Bye.",
                        "questions": [{"id": "q1", "text": "Q?", "key_points": ["k"]}]}
RUBRIC: dict[str, Any] = {"title": "R", "criteria": [
    {"id": "depth", "name": "Depth", "weight": 2, "description": "d"},
    {"id": "clarity", "name": "Clarity", "weight": 1, "description": "c"}]}


@pytest.fixture
def db() -> Db:
    return Db(FakeSupabase())


async def test_banks_are_scoped_to_owner(db: Db) -> None:
    mine = await db.insert_bank("u1", BANK)
    await db.insert_bank("u2", BANK)
    assert [b["id"] for b in await db.list_banks("u1")] == [mine["id"]]
    assert await db.get_bank(mine["id"], "u1") is not None
    assert await db.get_bank(mine["id"], "u2") is None
    assert await db.delete_bank(mine["id"], "u2") is False
    assert await db.delete_bank(mine["id"], "u1") is True
    assert await db.list_banks("u1") == []


async def test_rubrics_roundtrip(db: Db) -> None:
    r = await db.insert_rubric("u1", RUBRIC)
    got = await db.get_rubric(r["id"], "u1")
    assert got is not None and got["data"]["criteria"][0]["weight"] == 2
    assert len(await db.list_rubrics("u1")) == 1


async def test_interview_start_and_status(db: Db) -> None:
    row = await db.insert_interview("u1", BANK, RUBRIC)
    assert row["status"] == "IN_PROGRESS" and row["ended_at"] is None
    got = await db.get_interview(row["id"])
    assert got is not None and got["user_id"] == "u1" and got["bank_snapshot"] == BANK
    await db.set_status(row["id"], "ANALYZING")
    assert (await db.get_interview(row["id"]))["status"] == "ANALYZING"
    await db.set_status(row["id"], "COMPLETE", ended=True)
    got = await db.get_interview(row["id"])
    assert got["status"] == "COMPLETE" and got["ended_at"] is not None
    assert [i["id"] for i in await db.list_interviews("u1")] == [row["id"]]
    assert await db.get_interview("missing") is None


def _result() -> QuestionResult:
    grade = GradeOutput(transcript="I would use a token bucket.",
                        criteria=[CriterionScore(id="depth", score=3, evidence=["token bucket"], reason="ok"),
                                  CriterionScore(id="clarity", score=4, evidence=[], reason="clear")],
                        covered_points=["k"], missed_points=[], should_have_said=[], avoid_saying=[])
    return QuestionResult(position=1, question_id="q1", asked_text="Q?", followups=[], result=grade,
                          score=3.33, metrics=None, status="graded", prompt_version="grade-v1")


async def test_question_upsert_is_idempotent_per_position(db: Db) -> None:
    iv = await db.insert_interview("u1", BANK, RUBRIC)
    q = _result()
    await db.upsert_question(iv["id"], q)
    q2 = q.model_copy(update={"score": 4.0})
    await db.upsert_question(iv["id"], q2)
    rows = await db.list_questions(iv["id"])
    assert len(rows) == 1 and rows[0]["score"] == 4.0 and rows[0]["result"]["transcript"].startswith("I would")
    assert rows[0]["status"] == "graded"


async def test_report_insert_and_get(db: Db) -> None:
    iv = await db.insert_interview("u1", BANK, RUBRIC)
    analysis = AnalysisOutput(summary="s", strengths=["a"], improvements=[], say_more=[], avoid_saying=[])
    report = Report(interview_id=iv["id"], overall_score=3.5, criteria={"depth": 3.0, "clarity": 4.5},
                    questions=[_result()], analysis=analysis, prompt_version="analyze-v1")
    await db.insert_report(report)
    row = await db.get_report(iv["id"])
    assert row is not None
    assert row["overall_score"] == 3.5 and row["criteria"] == {"depth": 3.0, "clarity": 4.5}
    assert row["analysis"]["summary"] == "s" and row["prompt_version"] == "analyze-v1"
    assert await db.get_report("nope") is None
```

## Acceptance Criteria

- [ ] Migration contains the five tables verbatim, plus RLS enabled on all five with the policies above
- [ ] Users can only read their own interviews/questions/reports; banks/rubrics owner-scoped; backend writes via service role
- [ ] `Db` covers the three write points (start, graded question, end) and all reads the REST/WS routes need
- [ ] `get_db` dependency creates one async client per process and is overridable in tests
- [ ] `DECISIONS.md` lists the added constraints/indexes
- [ ] All tests passing (`make test`)
- [ ] No type errors (`cd backend && mypy app` or `ruff check`)
