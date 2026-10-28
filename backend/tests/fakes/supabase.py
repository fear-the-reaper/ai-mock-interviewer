"""In-memory stand-in for the supabase-py async query builder (the subset app.db uses)."""

from __future__ import annotations

import copy
import re
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

Row = dict[str, Any]

# Tables whose ids are `bigint generated always as identity` (AMI-37); others get UUIDs.
IDENTITY_TABLES = {"questions", "interviews"}
# Foreign keys the real schema enforces (migration 0003): child table, column, parent table, action.
FOREIGN_KEYS: list[tuple[str, str, str, str]] = [
    ("interview_items", "interview_id", "interviews", "cascade"),
    ("interview_items", "question_id", "questions", "no action"),
    ("interviews", "rubric_id", "rubrics", "no action"),
    ("sessions", "interview_id", "interviews", "set null"),
    ("session_questions", "session_id", "sessions", "cascade"),
    ("reports", "session_id", "sessions", "cascade"),
]


class FakeAPIError(Exception):
    """Like postgrest.exceptions.APIError: carries the Postgres error code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class _Query:
    def __init__(self, rows: list[Row], table: str, db: FakeSupabase | None = None) -> None:
        self.rows, self.table, self.db = rows, table, db
        self.op = "select"
        self.payload: Any = None
        self.conflict: list[str] = ["id"]
        self.filters: list[tuple[str, Any]] = []
        self.ordering: tuple[str, bool] | None = None
        self.lt_filters: list[tuple[str, Any]] = []
        self.lte_filters: list[tuple[str, Any]] = []
        self.or_groups: list[list[tuple[str, str, Any]]] = []
        self.in_filters: list[tuple[str, list[Any]]] = []
        self.contains_filters: list[tuple[str, list[Any]]] = []
        self.ilike_filters: list[tuple[str, str]] = []
        self.max_rows: int | None = None

    def select(self, cols: str = "*") -> _Query:
        self.op, self.payload = "select", cols
        return self

    def insert(self, row: Row | list[Row]) -> _Query:
        self.op, self.payload = "insert", row
        return self

    def upsert(self, row: Row, on_conflict: str | None = None) -> _Query:
        self.op, self.payload = "upsert", row
        if on_conflict:
            self.conflict = on_conflict.split(",")
        return self

    def update(self, values: Row) -> _Query:
        self.op, self.payload = "update", values
        return self

    def delete(self) -> _Query:
        self.op = "delete"
        return self

    def eq(self, col: str, val: Any) -> _Query:
        self.filters.append((col, val))
        return self

    def order(self, col: str, desc: bool = False) -> _Query:
        self.ordering = (col, desc)
        return self

    def lt(self, col: str, val: Any) -> _Query:
        self.lt_filters.append((col, val))
        return self

    def lte(self, col: str, val: Any) -> _Query:
        self.lte_filters.append((col, val))
        return self

    def in_(self, col: str, values: list[Any]) -> _Query:
        self.in_filters.append((col, list(values)))
        return self

    def contains(self, col: str, values: list[Any]) -> _Query:
        """Array contains (PostgREST `cs`)."""
        self.contains_filters.append((col, list(values)))
        return self

    def ilike(self, col: str, pattern: str) -> _Query:
        self.ilike_filters.append((col, pattern))
        return self

    def or_(self, expr: str) -> _Query:
        """PostgREST `or` filter: `col.eq.value,col.is.null` (values may be double-quoted)."""
        group: list[tuple[str, str, Any]] = []
        for part in _split_top(expr):
            col, op, val = part.split(".", 2)
            if len(val) >= 2 and val[0] == val[-1] == '"':
                val = val[1:-1]
            if op not in ("eq", "is"):
                raise AssertionError(f"fake or_ supports eq/is, not {op}")
            group.append((col, op, None if op == "is" and val == "null" else val))
        self.or_groups.append(group)
        return self

    def limit(self, n: int) -> _Query:
        self.max_rows = n
        return self

    def _match(self, r: Row) -> bool:
        return (
            all(r.get(c) == v for c, v in self.filters)
            and all(r.get(c) is not None and r.get(c) < v for c, v in self.lt_filters)
            and all(r.get(c) is not None and r.get(c) <= v for c, v in self.lte_filters)
            and all(r.get(c) in vs for c, vs in self.in_filters)
            and all(set(vs) <= set(r.get(c) or []) for c, vs in self.contains_filters)
            and all(_ilike(str(r.get(c) or ""), p) for c, p in self.ilike_filters)
            and all(
                any(
                    (r.get(c) is None) if op == "is" and v is None else r.get(c) == v
                    for c, op, v in group
                )
                for group in self.or_groups
            )
        )

    async def execute(self) -> SimpleNamespace:
        if self.op == "select":
            out = [copy.deepcopy(r) for r in self.rows if self._match(r)]
            if self.ordering:
                col, desc = self.ordering
                out.sort(key=lambda r: r.get(col), reverse=desc)
            if self.max_rows is not None:
                out = out[: self.max_rows]
            if self.payload != "*":
                cols = [c.strip() for c in self.payload.split(",")]
                out = [{c: r.get(c) for c in cols} for r in out]
            return SimpleNamespace(data=out)
        if self.op == "insert":
            rows = self.payload if isinstance(self.payload, list) else [self.payload]
            added = []
            for src in rows:
                r = {**src}
                if self.table in IDENTITY_TABLES:
                    assert "id" not in r, "identity column: generated always"
                    r["id"] = self.db.next_id(self.table) if self.db else len(self.rows) + 1
                r.setdefault("id", str(uuid.uuid4()))
                r.setdefault("created_at", datetime.now(UTC).isoformat())
                if self.table in IDENTITY_TABLES:
                    r.setdefault("updated_at", r["created_at"])
                if self.table == "sessions":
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
            r.setdefault("created_at", datetime.now(UTC).isoformat())
            self.rows.append(r)
            return SimpleNamespace(data=[copy.deepcopy(r)])
        if self.op == "update":
            hit = [r for r in self.rows if self._match(r)]
            for r in hit:
                r.update(self.payload)
                if self.table in IDENTITY_TABLES:
                    r["updated_at"] = datetime.now(UTC).isoformat()
            return SimpleNamespace(data=[copy.deepcopy(r) for r in hit])
        if self.op == "delete":
            hit = [r for r in self.rows if self._match(r)]
            if self.db is not None:
                self.db.on_delete(self.table, [r["id"] for r in hit if "id" in r])
            self.rows[:] = [r for r in self.rows if not self._match(r)]
            return SimpleNamespace(data=hit)
        raise AssertionError(self.op)


def _split_top(expr: str) -> list[str]:
    """Split on commas outside double quotes."""
    parts, cur, quoted = [], "", False
    for ch in expr:
        if ch == '"':
            quoted = not quoted
        if ch == "," and not quoted:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    return parts


def _ilike(value: str, pattern: str) -> bool:
    """SQL ILIKE with backslash escapes: % any run, _ one character."""
    out, i = "", 0
    while i < len(pattern):
        ch = pattern[i]
        if ch == "\\" and i + 1 < len(pattern):
            out += re.escape(pattern[i + 1])
            i += 2
            continue
        out += ".*" if ch == "%" else "." if ch == "_" else re.escape(ch)
        i += 1
    return re.fullmatch(out, value, re.IGNORECASE | re.S) is not None


class FakeSupabase:
    def __init__(self) -> None:
        self.tables: dict[str, list[Row]] = {}
        self._ids: dict[str, int] = {}

    def table(self, name: str) -> _Query:
        return _Query(self.tables.setdefault(name, []), name, self)

    def next_id(self, table: str) -> int:
        self._ids[table] = self._ids.get(table, 0) + 1
        return self._ids[table]

    def on_delete(self, parent: str, ids: list[Any]) -> None:
        """The schema's foreign-key actions for rows about to be deleted from `parent`."""
        if not ids:
            return
        for child, col, table, action in FOREIGN_KEYS:
            if table != parent:
                continue
            rows = self.tables.setdefault(child, [])
            refs = [r for r in rows if r.get(col) in ids]
            if not refs:
                continue
            if action == "no action":
                raise FakeAPIError(
                    "23503",
                    f'update or delete on table "{parent}" violates foreign key constraint '
                    f'"{child}_{col}_fkey" on table "{child}"',
                )
            if action == "set null":
                for r in refs:
                    r[col] = None
            elif action == "cascade":
                child_ids = [r["id"] for r in refs if "id" in r]
                self.on_delete(child, child_ids)
                rows[:] = [r for r in rows if r.get(col) not in ids]
