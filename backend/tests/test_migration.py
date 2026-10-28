import re
from pathlib import Path

SQL = Path(__file__).resolve().parents[1] / "supabase" / "migrations" / "0001_init.sql"


def test_migration_has_five_tables_with_rls_and_policies() -> None:
    sql = SQL.read_text()
    for t in ("question_banks", "rubrics", "interviews", "interview_questions", "reports"):
        assert re.search(rf"create table public\.{t} \(", sql), t
        assert re.search(rf"alter table public\.{t}\s+enable row level security", sql), t
    # per-operation policies: 4 each for banks and rubrics, select-only on the other three
    assert sql.count("create policy") == 11
    assert "primary key (interview_id, position)" in sql
    assert "references public.interviews on delete cascade" in sql
    assert "'IN_PROGRESS','ANALYZING','COMPLETE','CANCELLED','ABORTED','FAILED'" in sql
    # no user-side write policies on backend-owned tables
    for t in ("interviews", "interview_questions", "reports"):
        assert re.search(rf"on public\.{t}\n  for select to authenticated", sql), t
        for op in ("insert", "update", "delete", "all"):
            assert not re.search(rf"on public\.{t}\n  for {op}", sql), (t, op)


def test_policies_follow_supabase_best_practices() -> None:
    sql = SQL.read_text()
    # auth.uid() is always wrapped in a subselect (evaluated once per query, not per row)
    assert "(select auth.uid())" in sql
    assert not re.search(r"(?<!select )auth\.uid\(\)", sql)
    # every policy names its role; none use the deprecated auth.role()
    assert sql.count(" to authenticated") == 11
    assert "auth.role()" not in sql
    # update policies carry both using and with check (no reassigning owner_id)
    for t in ("question_banks", "rubrics"):
        pat = rf"on public\.{t}\n  for update to authenticated\n  using \(([^\n]*)\)\n  with check"
        assert re.search(pat, sql), t
    # no security definer helpers, no views
    assert "security definer" not in sql.lower()
    assert "create view" not in sql.lower()


def test_indexes_cover_policies_and_list_queries() -> None:
    sql = SQL.read_text()
    assert "on public.question_banks (owner_id, created_at desc)" in sql
    assert "on public.rubrics (owner_id, created_at desc)" in sql
    assert "on public.interviews (user_id, started_at desc)" in sql
    # auth.users references cascade so deleting a user never fails on our FKs
    assert sql.count("references auth.users on delete cascade") == 3
    # jsonb top-level shape guards
    assert sql.count("jsonb_typeof(") >= 7


def test_migration_has_no_credentials() -> None:
    sql = SQL.read_text().lower()
    for needle in ("password", "secret", "service_role_key", "eyj"):
        assert needle not in sql, needle
