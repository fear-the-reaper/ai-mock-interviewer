"""Supabase access: a thin async wrapper used by the REST routes, the WebSocket route and the
persistence hooks. The backend uses the service role, which bypasses RLS, so every query here
applies the same rules as the policies: a caller sees their own rows and shared starter rows
(`owner_id is null`), and writes only their own. Sessions are written at three points (start,
each graded question, end). Importable without Supabase configured: the client is created lazily.

AMI-37 data model v3 (docs/wave10-product.md §2, migration 0003): `questions`, `interviews`
(templates) with `interview_items`, `rubrics`; `sessions` (one attempt; the old `interviews`
table), `session_questions`, `reports` keyed by `session_id`."""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime
from typing import Any

from app.config import get_settings
from app.log import get_logger
from app.models import QuestionResult, Report

log = get_logger("db")

Row = dict[str, Any]

DEFAULT_LIMIT = 100  # list endpoints are bounded; clients page with `before`
MAX_LIMIT = 200

QUESTION_COLS = "id,owner_id,question,key_points,tags,created_at,updated_at"
# AMI-44: what the analysis history and the progress page need of a session.
HISTORY_COLS = "id,interview_id,started_at,ended_at,interview_snapshot,rubric_snapshot"
INTERVIEW_COLS = "id,owner_id,title,interviewer_persona,rubric_id,tags,created_at,updated_at"


class Db:
    """Every method returns plain dict rows; callers apply the Pydantic models."""

    def __init__(self, client: Any) -> None:  # Any: real AsyncClient or the test fake
        self.c = client

    # ---- questions to ask (AMI-64) -----------------------------------------------
    async def list_ask_questions(self, *, who: str | None = None) -> list[Row]:
        """The read-only questions a candidate can ask (migration 0008), in curated order (id),
        optionally those for one interview type. Not per user: every signed-in user sees all."""
        query = self.c.table("ask_questions").select("id,text,who")
        if who:
            query = query.contains("who", [who])
        r = await query.order("id").limit(MAX_LIMIT).execute()
        return list(r.data)

    # ---- rubrics ---------------------------------------------------------------
    async def list_rubrics(self, owner_id: str, *, limit: int = DEFAULT_LIMIT) -> list[Row]:
        r = (
            await self.c.table("rubrics")
            .select("id,owner_id,data,created_at")
            .or_(own_or_shared(owner_id))
            .order("created_at", desc=True)
            .limit(limit)
            .execute()
        )
        return [with_shared(row) for row in r.data]

    async def get_rubric(self, rubric_id: str, owner_id: str) -> Row | None:
        """Own or shared, with owner_id (None for a starter)."""
        return await self._get_visible("rubrics", "*", rubric_id, owner_id)

    async def insert_rubric(self, owner_id: str, data: dict[str, Any]) -> Row:
        return await self._insert("rubrics", {"owner_id": owner_id, "data": data})

    async def update_rubric(
        self, rubric_id: str, owner_id: str, data: dict[str, Any]
    ) -> Row | None:
        r = (
            await self.c.table("rubrics")
            .update({"data": data})
            .eq("id", rubric_id)
            .eq("owner_id", owner_id)
            .execute()
        )
        return dict(r.data[0]) if r.data else None

    async def delete_rubric(self, rubric_id: str, owner_id: str) -> bool:
        return await self._delete_owned("rubrics", rubric_id, owner_id)

    async def rubric_titles(self, rubric_ids: list[str]) -> dict[str, str | None]:
        if not rubric_ids:
            return {}
        r = (
            await self.c.table("rubrics")
            .select("id,data")
            .in_("id", sorted(set(rubric_ids)))
            .execute()
        )
        return {str(x["id"]): (x.get("data") or {}).get("title") for x in r.data}

    async def interviews_using_rubric(self, rubric_id: str) -> list[int]:
        r = await self.c.table("interviews").select("id").eq("rubric_id", rubric_id).execute()
        return sorted(int(x["id"]) for x in r.data)

    # ---- profiles (AMI-36; the browser writes them under RLS) --------------------
    async def get_profile(self, user_id: str) -> Row | None:
        r = await self.c.table("profiles").select("*").eq("id", user_id).execute()
        return r.data[0] if r.data else None

    # ---- questions -------------------------------------------------------------
    async def list_questions(
        self,
        owner_id: str,
        *,
        tag: str | None = None,
        q: str | None = None,
        limit: int = DEFAULT_LIMIT,
        before: str | None = None,
    ) -> list[Row]:
        """Own and starter questions, newest first (keyset on created_at)."""
        query = self.c.table("questions").select(QUESTION_COLS).or_(own_or_shared(owner_id))
        if tag:
            query = query.contains("tags", [tag])
        if q:
            query = query.ilike("question", f"%{like_escape(q)}%")
        if before:
            query = query.lt("created_at", before)
        r = await query.order("created_at", desc=True).limit(limit).execute()
        return [with_shared(row) for row in r.data]

    async def get_question(self, question_id: int, owner_id: str) -> Row | None:
        return await self._get_visible("questions", QUESTION_COLS, question_id, owner_id)

    async def visible_questions(self, question_ids: list[int], owner_id: str) -> dict[int, Row]:
        """id → row for the given ids the caller may use (own or starter)."""
        if not question_ids:
            return {}
        r = (
            await self.c.table("questions")
            .select(QUESTION_COLS)
            .in_("id", sorted(set(question_ids)))
            .or_(own_or_shared(owner_id))
            .execute()
        )
        return {int(x["id"]): x for x in r.data}

    async def insert_questions(self, owner_id: str, items: list[dict[str, Any]]) -> list[Row]:
        rows = [{"owner_id": owner_id, **item} for item in items]
        r = await self.c.table("questions").insert(rows).execute()
        return [with_shared(dict(x)) for x in r.data]

    async def update_question(
        self, question_id: int, owner_id: str, values: dict[str, Any]
    ) -> Row | None:
        r = (
            await self.c.table("questions")
            .update(values)
            .eq("id", question_id)
            .eq("owner_id", owner_id)
            .execute()
        )
        return with_shared(dict(r.data[0])) if r.data else None

    async def delete_question(self, question_id: int, owner_id: str) -> bool:
        return await self._delete_owned("questions", question_id, owner_id)

    async def question_usage(self, owner_id: str, question_ids: list[int]) -> dict[int, int]:
        """AMI-43 `used_in`: question id → how many of the caller's own interviews contain it,
        for a page of questions in two queries. AMI-63: the caller's interviews first, so a page
        of up to 1000 questions never puts 1000 ids in the request URL, and other users'
        interviews that use the starters are never read."""
        if not question_ids:
            return {}
        own = (
            await self.c.table("interviews").select("id").eq("owner_id", owner_id).execute()
        ).data
        mine = sorted({int(x["id"]) for x in own})
        if not mine:
            return {}
        items = (
            await self.c.table("interview_items")
            .select("interview_id,question_id")
            .in_("interview_id", mine)
            .execute()
        ).data
        wanted = set(question_ids)
        return dict(Counter(q for x in items if (q := int(x["question_id"])) in wanted))

    async def interviews_using_question(self, question_id: int) -> list[int]:
        r = (
            await self.c.table("interview_items")
            .select("interview_id")
            .eq("question_id", question_id)
            .execute()
        )
        return sorted({int(x["interview_id"]) for x in r.data})

    # ---- interviews (templates) ------------------------------------------------
    async def list_interviews(
        self,
        owner_id: str,
        *,
        tag: str | None = None,
        limit: int = DEFAULT_LIMIT,
        before: str | None = None,
    ) -> list[Row]:
        query = self.c.table("interviews").select(INTERVIEW_COLS).or_(own_or_shared(owner_id))
        if tag:
            query = query.contains("tags", [tag])
        if before:
            query = query.lt("created_at", before)
        r = await query.order("created_at", desc=True).limit(limit).execute()
        return list(r.data)

    async def get_interview(self, interview_id: int, owner_id: str) -> Row | None:
        """Own or starter, with owner_id."""
        return await self._get_visible("interviews", INTERVIEW_COLS, interview_id, owner_id)

    async def interview_items(self, interview_ids: list[int]) -> dict[int, list[int]]:
        """interview id → its question ids in order, for a page of interviews in one query."""
        if not interview_ids:
            return {}
        r = (
            await self.c.table("interview_items")
            .select("interview_id,position,question_id")
            .in_("interview_id", sorted(set(interview_ids)))
            .execute()
        )
        out: dict[int, list[tuple[int, int]]] = {}
        for x in r.data:
            out.setdefault(int(x["interview_id"]), []).append(
                (int(x["position"]), int(x["question_id"]))
            )
        return {k: [qid for _, qid in sorted(v)] for k, v in out.items()}

    async def insert_interview(
        self, owner_id: str, values: dict[str, Any], question_ids: list[int]
    ) -> Row:
        row = await self._insert("interviews", {"owner_id": owner_id, **values})
        try:
            await self._insert_items(int(row["id"]), question_ids)
        except Exception:
            # No transaction across two Data API calls: undo the template if its items fail.
            await self.c.table("interviews").delete().eq("id", row["id"]).execute()
            raise
        return row

    async def update_interview(
        self,
        interview_id: int,
        owner_id: str,
        values: dict[str, Any],
        question_ids: list[int] | None,
    ) -> Row | None:
        if values:
            r = (
                await self.c.table("interviews")
                .update(values)
                .eq("id", interview_id)
                .eq("owner_id", owner_id)
                .execute()
            )
            if not r.data:
                return None
        if question_ids is not None:
            old = (await self.interview_items([interview_id])).get(interview_id, [])
            await (
                self.c.table("interview_items").delete().eq("interview_id", interview_id).execute()
            )
            try:
                await self._insert_items(interview_id, question_ids)
            except Exception:
                await self._insert_items(interview_id, old)  # put the previous order back
                raise
        return await self.get_interview(interview_id, owner_id)

    async def delete_interview(self, interview_id: int, owner_id: str) -> bool:
        """Its items go with it (cascade); sessions keep their snapshot (interview_id → null)."""
        return await self._delete_owned("interviews", interview_id, owner_id)

    async def _insert_items(self, interview_id: int, question_ids: list[int]) -> None:
        if not question_ids:
            return
        rows = [
            {"interview_id": interview_id, "position": i, "question_id": qid}
            for i, qid in enumerate(question_ids, 1)
        ]
        await self.c.table("interview_items").insert(rows).execute()

    # ---- sessions (write point 1: start) ---------------------------------------
    async def insert_session(
        self,
        user_id: str,
        interview_id: int | None,
        interview_snapshot: dict[str, Any],
        rubric_snapshot: dict[str, Any],
        *,
        opening: str | None = None,
        closing: str | None = None,
    ) -> Row:
        row = await self._insert(
            "sessions",
            {
                "user_id": user_id,
                "interview_id": interview_id,
                "interview_snapshot": interview_snapshot,
                "rubric_snapshot": rubric_snapshot,
                "status": "IN_PROGRESS",
                "opening": opening,
                "closing": closing,
            },
        )
        log.info(
            "session=%s inserted status=IN_PROGRESS user=%s interview=%s",
            row.get("id"),
            user_id,
            interview_id,
        )
        return row

    async def get_session(self, session_id: str) -> Row | None:
        r = await self.c.table("sessions").select("*").eq("id", session_id).execute()
        return r.data[0] if r.data else None

    async def list_sessions(
        self,
        user_id: str,
        *,
        interview_id: int | None = None,
        limit: int = DEFAULT_LIMIT,
        before: str | None = None,
    ) -> list[Row]:
        """Newest first; keyset pagination on started_at (`before` = the last row's started_at)."""
        q = (
            self.c.table("sessions")
            .select("id,interview_id,status,started_at,ended_at,interview_snapshot")
            .eq("user_id", user_id)
        )
        if interview_id is not None:
            q = q.eq("interview_id", interview_id)
        if before:
            q = q.lt("started_at", before)
        r = await q.order("started_at", desc=True).limit(limit).execute()
        return list(r.data)

    async def session_counts(self, user_id: str, interview_ids: list[int]) -> dict[int, int]:
        """interview id → the caller's number of sessions (attempts), for a page in one query."""
        if not interview_ids:
            return {}
        r = (
            await self.c.table("sessions")
            .select("interview_id")
            .eq("user_id", user_id)
            .in_("interview_id", sorted(set(interview_ids)))
            .execute()
        )
        return dict(Counter(int(x["interview_id"]) for x in r.data))

    async def best_scores(self, user_id: str, interview_ids: list[int]) -> dict[int, float]:
        """AMI-43 `best_score`: interview id → the highest overall_score among the caller's
        completed sessions with a report, for a page of interviews in two queries."""
        if not interview_ids:
            return {}
        rows = (
            await self.c.table("sessions")
            .select("id,interview_id")
            .eq("user_id", user_id)
            .eq("status", "COMPLETE")
            .in_("interview_id", sorted(set(interview_ids)))
            .execute()
        ).data
        scores = await self.overall_scores([str(r["id"]) for r in rows])
        best: dict[int, float] = {}
        for r in rows:
            s = scores.get(str(r["id"]))
            if s is not None:
                iid = int(r["interview_id"])
                best[iid] = max(best.get(iid, float(s)), float(s))
        return best

    async def completed_sessions(self, user_id: str, interview_id: int) -> list[Row]:
        """The caller's COMPLETE sessions of one interview, oldest first."""
        r = (
            await self.c.table("sessions")
            .select(HISTORY_COLS)
            .eq("user_id", user_id)
            .eq("interview_id", interview_id)
            .eq("status", "COMPLETE")
            .order("started_at")
            .execute()
        )
        return list(r.data)

    async def recent_completed_sessions(
        self,
        user_id: str,
        *,
        limit: int = DEFAULT_LIMIT,
        oldest_first: bool = False,
        until: str | None = None,
    ) -> list[Row]:
        """AMI-44: the caller's COMPLETE sessions across all interviews, newest first (or the
        newest `limit` of them oldest first, for timelines). AMI-45 `until`: only sessions that
        started at or before that time (a report's tracking as of its own session)."""
        q = (
            self.c.table("sessions")
            .select(HISTORY_COLS)
            .eq("user_id", user_id)
            .eq("status", "COMPLETE")
        )
        if until:
            q = q.lte("started_at", until)
        r = await q.order("started_at", desc=True).limit(limit).execute()
        rows = list(r.data)
        return rows[::-1] if oldest_first else rows

    async def set_status(self, session_id: str, status: str, *, ended: bool = False) -> None:
        values: dict[str, Any] = {"status": status}
        if ended:
            values["ended_at"] = datetime.now(UTC).isoformat()
        await self.c.table("sessions").update(values).eq("id", session_id).execute()
        log.info("session=%s status=%s ended=%s", session_id, status, ended)

    # ---- session questions (write point 2: each graded question) ----------------
    async def upsert_question(self, session_id: str, q: QuestionResult) -> None:
        row = {"session_id": session_id, **q.model_dump(mode="json")}
        await (
            self.c.table("session_questions")
            .upsert(row, on_conflict="session_id,position")
            .execute()
        )
        log.info(
            "session=%s question=%s position=%d status=%s score=%s saved",
            session_id,
            q.question_id,
            q.position,
            q.status,
            q.score,
        )

    async def list_session_questions(self, session_id: str) -> list[Row]:
        r = (
            await self.c.table("session_questions")
            .select("*")
            .eq("session_id", session_id)
            .order("position")
            .execute()
        )
        return list(r.data)

    # ---- report (write point 3: end) -------------------------------------------
    async def insert_report(self, report: Report, **extra: Any) -> None:
        """`extra`: AMI-41 columns (interview_summary, progress, deltas) when present."""
        row = {
            "session_id": report.interview_id,
            "overall_score": report.overall_score,
            "criteria": report.criteria,
            "analysis": report.analysis.model_dump(mode="json"),
            "prompt_version": report.prompt_version,
            **{  # AMI-41 columns, only when set (older reports and the CLI leave them out)
                k: v
                for k, v in (
                    ("interview_summary", report.interview_summary),
                    ("progress", report.progress),
                    ("deltas", report.deltas),
                )
                if v is not None
            },
            **extra,
        }
        await self.c.table("reports").upsert(row, on_conflict="session_id").execute()
        log.info("session=%s report saved overall=%s", report.interview_id, report.overall_score)

    async def get_report(self, session_id: str) -> Row | None:
        r = await self.c.table("reports").select("*").eq("session_id", session_id).execute()
        return r.data[0] if r.data else None

    async def reports_for(self, session_ids: list[str]) -> dict[str, Row]:
        """session id → report row, for a page of sessions (one query per 100 ids)."""
        out: dict[str, Row] = {}
        ids = list(dict.fromkeys(session_ids))
        for i in range(0, len(ids), 100):
            r = (
                await self.c.table("reports")
                .select("session_id,overall_score,criteria,analysis,created_at")
                .in_("session_id", ids[i : i + 100])
                .execute()
            )
            out.update({str(x["session_id"]): x for x in r.data})
        return out

    async def overall_scores(self, session_ids: list[str]) -> dict[str, Any]:
        """AMI-35: session id → the report's overall_score (absent without a report)."""
        return {k: v.get("overall_score") for k, v in (await self.reports_for(session_ids)).items()}

    # ---- helpers ---------------------------------------------------------------
    async def _get_visible(self, table: str, cols: str, row_id: Any, owner_id: str) -> Row | None:
        r = (
            await self.c.table(table)
            .select(cols)
            .eq("id", row_id)
            .or_(own_or_shared(owner_id))
            .execute()
        )
        return r.data[0] if r.data else None

    async def _insert(self, table: str, row: Row) -> Row:
        r = await self.c.table(table).insert(row).execute()
        return dict(r.data[0])

    async def _delete_owned(self, table: str, row_id: Any, owner_id: str) -> bool:
        r = await self.c.table(table).delete().eq("id", row_id).eq("owner_id", owner_id).execute()
        return bool(r.data)


def own_or_shared(owner_id: str) -> str:
    """PostgREST `or` filter: the caller's rows or shared ones. The id comes from a verified
    token; it is quoted so reserved characters cannot change the filter."""
    if '"' in owner_id or "\\" in owner_id:
        raise ValueError("unexpected character in owner id")
    return f'owner_id.eq."{owner_id}",owner_id.is.null'


def with_shared(row: Row) -> Row:
    """The row as the API returns it: `shared` instead of owner_id."""
    out = {k: v for k, v in row.items() if k != "owner_id"}
    out["shared"] = row.get("owner_id") is None
    return out


def like_escape(text: str) -> str:
    """A search term for ILIKE: wildcards in it match literally."""
    t = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return t.replace("*", "")


def is_fk_violation(exc: BaseException) -> bool:
    """Postgres 23503 (foreign key) from the Data API: a row still in use."""
    return str(getattr(exc, "code", "")) == "23503"


class DbNotConfigured(RuntimeError):
    """Raised when a route needs Supabase but SUPABASE_URL / SUPABASE_SERVICE_KEY are unset."""


_client: Any = None


async def get_db() -> Db:
    """FastAPI dependency. One async client per process; tests override this dependency."""
    global _client
    if _client is None:
        s = get_settings()
        if not s.SUPABASE_URL or not s.supabase_server_key:
            raise DbNotConfigured(
                "SUPABASE_URL and SUPABASE_SECRET_KEY (or legacy SUPABASE_SERVICE_KEY) must be set"
            )
        from supabase import create_async_client  # imported lazily: the dev room runs without it

        # One client per process: supabase-py's AsyncClient keeps an httpx connection pool,
        # and the Data API sits behind Supabase's pooler, so no per-request connections.
        _client = await create_async_client(s.SUPABASE_URL, s.supabase_server_key)
        log.info("supabase client created for %s", s.SUPABASE_URL)
    return Db(_client)


def reset() -> None:
    """Drop the cached client (tests)."""
    global _client
    _client = None
