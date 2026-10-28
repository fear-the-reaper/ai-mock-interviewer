"""Wave 9 backend: AMI-32 (mandatory name) and AMI-34's migration 0002 (shared starter bank and
rubric; AMI-37's 0003 turns that bank into starter questions and an interview). The API tests
moved to tests/test_api.py with the v3 model. Fake Supabase, fake bridges, no live calls."""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.auth import account_name, valid_name
from app.db import Db
from app.models import load_bank, load_rubric
from app.starters import STARTER_BANK_ID, STARTER_RUBRIC_ID
from tests.fakes.supabase import FakeSupabase
from tests.v3_seed import RUBRIC, snapshot

BACKEND = Path(__file__).resolve().parents[1]
MIGRATION = BACKEND / "supabase" / "migrations" / "0002_shared_starters.sql"


# ---- AMI-34: the migration ----------------------------------------------------------------------


def migration_rows() -> dict[str, tuple[str, dict[str, Any]]]:
    """table → (id, data) of the starter inserts in 0002_shared_starters.sql."""
    sql = MIGRATION.read_text()
    found = re.findall(
        r"insert into public\.(\w+) \(id, owner_id, data\)\s*values \(\s*'([0-9a-f-]{36})',\s*"
        r"null,\s*\$starter\$(.*?)\$starter\$::jsonb\s*\)\s*on conflict \(id\) do nothing;",
        sql,
        re.S,
    )
    return {table: (row_id, json.loads(data)) for table, row_id, data in found}


def test_migration_policies_are_select_only_for_shared_rows_and_idempotent() -> None:
    sql = MIGRATION.read_text()
    for table, name in (("question_banks", "banks"), ("rubrics", "rubrics")):
        policy = f'"{name}: shared select" on public.{table}'
        assert f"drop policy if exists {policy};" in sql
        assert (
            f"create policy {policy}\n  for select to authenticated\n  using (owner_id is null);"
            in sql
        )
    assert sql.count("on conflict (id) do nothing;") == 2
    statements = [s.strip().lower() for s in sql.split(";") if s.strip()]
    code = [re.sub(r"--[^\n]*", "", s).strip() for s in statements]
    assert not any(
        c.startswith(("update", "delete", "alter", "grant", "create table")) for c in code
    )
    assert "for insert" not in sql and "for update" not in sql and "for delete" not in sql


def test_migration_data_is_the_sample_bank_and_rubric_with_fixed_ids() -> None:
    rows = migration_rows()
    assert rows["question_banks"][0] == STARTER_BANK_ID
    assert rows["rubrics"][0] == STARTER_RUBRIC_ID
    bank_file = BACKEND / "samples" / "general-bank-v2.json"
    rubric_file = BACKEND / "samples" / "general-rubric.json"
    assert rows["question_banks"][1] == json.loads(bank_file.read_text())
    assert rows["rubrics"][1] == json.loads(rubric_file.read_text())
    load_bank(bank_file), load_rubric(rubric_file)  # both validate


# ---- AMI-32: the name is mandatory ------------------------------------------------------------


def test_account_name_and_dev_name_rules() -> None:
    assert account_name({"user_metadata": {"full_name": "  Sam Lee "}}) == "Sam Lee"
    assert account_name({"user_metadata": {"name": "Sam"}}) == "Sam"
    assert account_name({"user_metadata": {"full_name": " "}}) is None
    assert account_name({}) is None
    assert valid_name(" Sam ") == "Sam" and valid_name("x" * 60) == "x" * 60
    assert valid_name("x" * 61) is None and valid_name("  ") is None and valid_name(3) is None


# ---- AMI-32: /ws/call ------------------------------------------------------------------------


def test_ws_call_without_a_name_closes_4422_before_starting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.db import get_db
    from app.main import app
    from app.routes.call import get_bridge_factory
    from tests.test_ws_call import SECRET, token

    monkeypatch.setenv("SUPABASE_JWT_SECRET", SECRET)
    from app.config import get_settings

    get_settings.cache_clear()
    fake_db = Db(FakeSupabase())
    row = asyncio.run(fake_db.insert_session("user-1", None, snapshot(), RUBRIC))
    made: list[Any] = []

    async def dep() -> Db:
        return fake_db

    app.dependency_overrides[get_db] = dep
    app.dependency_overrides[get_bridge_factory] = lambda: lambda c, s: made.append(c)
    try:
        with TestClient(app) as c, c.websocket_connect("/ws/call") as ws:
            ws.send_text(
                json.dumps(
                    {"event": "auth", "session_id": row["id"], "token": token(user_metadata={})}
                )
            )
            with pytest.raises(WebSocketDisconnect) as e:
                ws.receive_text()
            assert e.value.code == 4422 and e.value.reason == "name required"
    finally:
        app.dependency_overrides.clear()
        get_settings.cache_clear()
    assert made == []  # no bridge, no Live session
    assert asyncio.run(fake_db.get_session(row["id"]))["status"] == "IN_PROGRESS"
