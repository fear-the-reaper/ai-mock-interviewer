"""REST under /api (docs/wave10-product.md §2): questions, interviews (templates), rubrics,
sessions (one attempt each) and their reports. Bearer Supabase JWT on every route.

Starter rows (`owner_id is null`) are listed with `shared: true` and are read-only: PATCH and
DELETE on them answer 403. The backend uses the service role, so these routes enforce what the
RLS policies of migration 0003 enforce for direct Data API access."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.auth import account_name, greeting_name
from app.config import get_settings
from app.db import DEFAULT_LIMIT, MAX_LIMIT, Db, get_db, is_fk_violation, with_shared
from app.delivery import delivery_summary
from app.interview_model import (
    INTERVIEW_TYPES,
    InterviewIn,
    InterviewPatch,
    QuestionIn,
    QuestionPatch,
    build_snapshot,
    normalize_tags,
    parse_import,
)
from app.lm.opening import write_opening
from app.log import get_logger
from app.models import AnalysisOutput, QuestionResult, Report, Rubric
from app.netconfig import ice_servers
from app.practise import practise_next
from app.progress import criterion_names, improvement_id
from app.routes.deps import current_claims, current_user_id
from app.rubric_edits import CriterionEdit, UnknownCriterion, apply_rubric_edits
from app.tracks import build_threads, public_threads, tracking

router = APIRouter(prefix="/api")
log = get_logger("api")

UserDep = Depends(current_user_id)
ClaimsDep = Depends(current_claims)
DbDep = Depends(get_db)

Row = dict[str, Any]

LimitQ = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT)
# AMI-63: GET /questions only. The whole library (245 starters plus the caller's own) in one call,
# up to Supabase's default max rows; every other list keeps MAX_LIMIT.
QUESTIONS_MAX_LIMIT = 1000
QuestionsLimitQ = Query(DEFAULT_LIMIT, ge=1, le=QUESTIONS_MAX_LIMIT)
BeforeQ = Query(None, description="keyset cursor: the created_at / started_at of the last row")
TagQ = Query(None, max_length=30)
SearchQ = Query(None, max_length=100)
WhoQ = Query(None, max_length=30, description="one interview type: " + ", ".join(INTERVIEW_TYPES))

ImportBody = Body(..., description="a list of questions, or an old bank JSON")

STARTER_READ_ONLY = "starter content is read-only"
# Practise next reads up to this many library rows in one query (Supabase's default max rows).
PRACTISE_LIBRARY_LIMIT = 1000


def _tag(tag: str | None) -> str | None:
    if not tag:
        return None
    try:
        tags = normalize_tags([tag])
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    return tags[0] if tags else None


def _in_use(detail: str, interviews: list[int]) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": detail, "interviews": interviews})


# ---- WebRTC ----------------------------------------------------------------------
@router.get("/rtc/config")
async def rtc_config(response: Response, user: str = UserDep) -> Row:
    """AMI-53: the browser's ICE servers, `{"ice_servers": [{urls, username?, credential?}]}`,
    the same list aiortc uses (ICE_SERVERS; Google STUN in production by default). Served here,
    signed in and uncached, so TURN credentials can later be issued per user server-side."""
    response.headers["Cache-Control"] = "no-store"
    servers = ice_servers(get_settings())
    log.info("user=%s rtc config: %d ice server(s)", user, len(servers))
    return {"ice_servers": [s.browser() for s in servers]}


# ---- questions -----------------------------------------------------------------
@router.get("/questions")
async def list_questions(
    user: str = UserDep,
    db: Db = DbDep,
    tag: str | None = TagQ,
    q: str | None = SearchQ,
    limit: int = QuestionsLimitQ,
    before: str | None = BeforeQ,
) -> list[Row]:
    """Own and starter questions, newest first: `{id, question, key_points, tags, shared,
    created_at, updated_at, used_in}`. `tag` filters by one tag, `q` searches the text;
    `used_in` (AMI-43) counts the caller's own interviews that contain the question.
    `limit` goes up to QUESTIONS_MAX_LIMIT (AMI-63), so one call returns the whole library;
    the `before` cursor is created_at alone and can skip rows sharing a timestamp."""
    rows = await db.list_questions(
        user, tag=_tag(tag), q=(q or "").strip() or None, limit=limit, before=before
    )
    usage = await db.question_usage(user, [int(r["id"]) for r in rows])
    return [{**r, "used_in": usage.get(int(r["id"]), 0)} for r in rows]


@router.post("/questions", status_code=201)
async def create_question(body: QuestionIn, user: str = UserDep, db: Db = DbDep) -> Row:
    [row] = await db.insert_questions(user, [body.model_dump()])
    log.info("user=%s question created id=%s tags=%s", user, row["id"], row.get("tags"))
    return row


@router.post("/questions/import", status_code=201)
async def import_questions(
    payload: Any = ImportBody, user: str = UserDep, db: Db = DbDep
) -> list[Row]:
    """A list of questions, or an old bank JSON (its questions' `text` and `key_points`)."""
    try:
        items = parse_import(payload)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    rows = await db.insert_questions(user, [i.model_dump() for i in items])
    log.info("user=%s imported %d questions", user, len(rows))
    return rows


@router.patch("/questions/{question_id}")
async def update_question(
    question_id: int, body: QuestionPatch, user: str = UserDep, db: Db = DbDep
) -> Row:
    row = await db.get_question(question_id, user)
    if row is None:
        raise HTTPException(404, "question not found")
    if row.get("owner_id") is None:
        raise HTTPException(403, STARTER_READ_ONLY)
    values = body.model_dump(exclude_none=True)
    if not values:
        return with_shared(row)
    updated = await db.update_question(question_id, user, values)
    if updated is None:
        raise HTTPException(404, "question not found")
    return updated


@router.delete("/questions/{question_id}", status_code=204, response_model=None)
async def delete_question(
    question_id: int, user: str = UserDep, db: Db = DbDep
) -> Response | JSONResponse:
    row = await db.get_question(question_id, user)
    if row is None:
        raise HTTPException(404, "question not found")
    if row.get("owner_id") is None:
        raise HTTPException(403, STARTER_READ_ONLY)
    used = await db.interviews_using_question(question_id)
    if used:
        return _in_use("question_in_use", used)
    try:
        await db.delete_question(question_id, user)
    except Exception as e:
        if is_fk_violation(e):  # added to an interview in the meantime
            return _in_use("question_in_use", await db.interviews_using_question(question_id))
        raise
    return Response(status_code=204)


# ---- interviews (templates) ----------------------------------------------------
async def _interview_rows(db: Db, user: str, rows: list[Row]) -> list[Row]:
    """API rows for a page of templates: question ids and count, rubric title, the caller's
    attempts; three extra queries per page, not per row."""
    ids = [int(r["id"]) for r in rows]
    items = await db.interview_items(ids)
    titles = await db.rubric_titles([str(r["rubric_id"]) for r in rows])
    attempts = await db.session_counts(user, ids)
    best = await db.best_scores(user, ids)  # AMI-43
    out = []
    for r in rows:
        qids = items.get(int(r["id"]), [])
        out.append(
            {
                **with_shared(r),
                "question_ids": qids,
                "question_count": len(qids),
                "rubric_title": titles.get(str(r["rubric_id"])),
                "attempts": attempts.get(int(r["id"]), 0),
                "best_score": best.get(int(r["id"])),
            }
        )
    return out


async def _full_interview(db: Db, user: str, row: Row) -> Row:
    [out] = await _interview_rows(db, user, [row])
    visible = await db.visible_questions(out["question_ids"], user)
    out["questions"] = [with_shared(visible[q]) for q in out["question_ids"] if q in visible]
    return out


async def _check_parts(
    db: Db, user: str, question_ids: list[int] | None, rubric_id: str | None
) -> None:
    """An interview may use only the caller's own or starter questions and rubric."""
    if question_ids is not None:
        visible = await db.visible_questions(question_ids, user)
        missing = [q for q in question_ids if q not in visible]
        if missing:
            raise HTTPException(422, f"unknown question id(s): {missing}")
    if rubric_id is not None and await db.get_rubric(rubric_id, user) is None:
        raise HTTPException(422, "unknown rubric id")


@router.get("/interviews")
async def list_interviews(
    user: str = UserDep,
    db: Db = DbDep,
    tag: str | None = TagQ,
    limit: int = LimitQ,
    before: str | None = BeforeQ,
) -> list[Row]:
    """Own and starter templates, newest first: `{id, title, interviewer_persona, rubric_id,
    tags, shared, question_ids, question_count, rubric_title, attempts, created_at,
    updated_at}`."""
    rows = await db.list_interviews(user, tag=_tag(tag), limit=limit, before=before)
    return await _interview_rows(db, user, rows)


@router.get("/interviews/{interview_id}")
async def get_interview(interview_id: int, user: str = UserDep, db: Db = DbDep) -> Row:
    """The template with its `questions` expanded, in order."""
    row = await db.get_interview(interview_id, user)
    if row is None:
        raise HTTPException(404, "interview not found")
    return await _full_interview(db, user, row)


@router.post("/interviews", status_code=201)
async def create_interview(body: InterviewIn, user: str = UserDep, db: Db = DbDep) -> Row:
    await _check_parts(db, user, body.question_ids, body.rubric_id)
    values = body.model_dump(exclude={"question_ids"})
    row = await db.insert_interview(user, values, body.question_ids)
    log.info(
        "user=%s interview created id=%s questions=%d rubric=%s",
        user,
        row["id"],
        len(body.question_ids),
        body.rubric_id,
    )
    return await _full_interview(db, user, row)


@router.patch("/interviews/{interview_id}")
async def update_interview(
    interview_id: int, body: InterviewPatch, user: str = UserDep, db: Db = DbDep
) -> Row:
    row = await db.get_interview(interview_id, user)
    if row is None:
        raise HTTPException(404, "interview not found")
    if row.get("owner_id") is None:
        raise HTTPException(403, STARTER_READ_ONLY)
    await _check_parts(db, user, body.question_ids, body.rubric_id)
    values = body.model_dump(exclude_none=True, exclude={"question_ids"})
    updated = await db.update_interview(interview_id, user, values, body.question_ids)
    if updated is None:
        raise HTTPException(404, "interview not found")
    return await _full_interview(db, user, updated)


@router.delete("/interviews/{interview_id}", status_code=204)
async def delete_interview(interview_id: int, user: str = UserDep, db: Db = DbDep) -> Response:
    """Past sessions keep their snapshot; their interview_id becomes null."""
    row = await db.get_interview(interview_id, user)
    if row is None:
        raise HTTPException(404, "interview not found")
    if row.get("owner_id") is None:
        raise HTTPException(403, STARTER_READ_ONLY)
    await db.delete_interview(interview_id, user)
    return Response(status_code=204)


@router.get("/interviews/{interview_id}/progress")
async def interview_progress(interview_id: int, user: str = UserDep, db: Db = DbDep) -> list[Row]:
    """The caller's completed sessions of this interview, oldest first:
    `{session_id, ended_at, overall_score, criteria}`."""
    if await db.get_interview(interview_id, user) is None:
        raise HTTPException(404, "interview not found")
    sessions = await db.completed_sessions(user, interview_id)
    reports = await db.reports_for([str(s["id"]) for s in sessions])
    out = []
    for s in sessions:
        rep = reports.get(str(s["id"]))
        out.append(
            {
                "session_id": s["id"],
                "ended_at": s.get("ended_at"),
                "overall_score": rep.get("overall_score") if rep else None,
                "criteria": rep.get("criteria") if rep else None,
            }
        )
    return out


# ---- questions to ask (AMI-64) ----------------------------------------------------
@router.get("/ask-questions")
async def list_ask_questions(
    user: str = UserDep, db: Db = DbDep, who: str | None = WhoQ
) -> list[Row]:
    """The questions a candidate can ask their interviewers, `[{id, text, who}]` in curated
    order; `who` lists the interview types to ask it in (INTERVIEW_TYPES). `?who=` filters by
    one type; an unknown type answers 422. Read-only starter content, the same for every user."""
    if who and who not in INTERVIEW_TYPES:
        raise HTTPException(422, f"who must be one of: {', '.join(INTERVIEW_TYPES)}")
    rows = await db.list_ask_questions(who=who or None)
    log.info("user=%s ask questions who=%s: %d row(s)", user, who or "all", len(rows))
    return rows


# ---- rubrics -------------------------------------------------------------------
@router.get("/rubrics")
async def list_rubrics(user: str = UserDep, db: Db = DbDep, limit: int = LimitQ) -> list[Row]:
    """Own and starter rubrics, newest first: `{id, data, created_at, shared}`."""
    return await db.list_rubrics(user, limit=limit)


@router.post("/rubrics", status_code=201)
async def create_rubric(rubric: Rubric, user: str = UserDep, db: Db = DbDep) -> Row:
    row = await db.insert_rubric(user, rubric.model_dump(mode="json"))
    log.info("user=%s rubric created id=%s title=%r", user, row.get("id"), rubric.title)
    return with_shared(row)


@router.patch("/rubrics/{rubric_id}")
async def update_rubric(rubric_id: str, rubric: Rubric, user: str = UserDep, db: Db = DbDep) -> Row:
    """Replace a rubric's content (the app's rubric form). 403 on the starter."""
    row = await db.get_rubric(rubric_id, user)
    if row is None:
        raise HTTPException(404, "rubric not found")
    if row.get("owner_id") is None:
        raise HTTPException(403, STARTER_READ_ONLY)
    updated = await db.update_rubric(rubric_id, user, rubric.model_dump(mode="json"))
    if updated is None:
        raise HTTPException(404, "rubric not found")
    return with_shared(updated)


@router.delete("/rubrics/{rubric_id}", status_code=204, response_model=None)
async def delete_rubric(
    rubric_id: str, user: str = UserDep, db: Db = DbDep
) -> Response | JSONResponse:
    row = await db.get_rubric(rubric_id, user)
    if row is None:
        raise HTTPException(404, "rubric not found")
    if row.get("owner_id") is None:
        raise HTTPException(403, STARTER_READ_ONLY)
    used = await db.interviews_using_rubric(rubric_id)
    if used:
        return _in_use("rubric_in_use", used)
    try:
        await db.delete_rubric(rubric_id, user)
    except Exception as e:
        if is_fk_violation(e):
            return _in_use("rubric_in_use", await db.interviews_using_rubric(rubric_id))
        raise
    return Response(status_code=204)


# ---- sessions --------------------------------------------------------------------
class CreateSession(BaseModel):
    interview_id: int
    rubric_edits: list[CriterionEdit] = []


@router.post("/sessions", status_code=201)
async def create_session(
    body: CreateSession, claims: dict[str, Any] = ClaimsDep, db: Db = DbDep
) -> dict[str, str]:
    """Start one attempt: the interview, its questions and the (edited) rubric are snapshotted
    on the session. 422 `name_required` without a name on the account, `profile_required`
    without a profile row (AMI-36)."""
    user = str(claims["sub"])
    if account_name(claims) is None:
        log.warning("user=%s session refused: the account has no name", user)
        raise HTTPException(422, "name_required")
    if await db.get_profile(user) is None:
        log.warning("user=%s session refused: no profile", user)
        raise HTTPException(422, "profile_required")
    interview = await db.get_interview(body.interview_id, user)
    if interview is None:
        raise HTTPException(404, "interview not found")
    qids = (await db.interview_items([body.interview_id])).get(body.interview_id, [])
    visible = await db.visible_questions(qids, user)
    questions = [visible[q] for q in qids if q in visible]
    if not questions:
        raise HTTPException(422, "the interview has no questions")
    rubric_row = await db.get_rubric(str(interview["rubric_id"]), user)
    if rubric_row is None:
        raise HTTPException(422, "the interview's rubric is not available")
    try:
        rubric = apply_rubric_edits(Rubric.model_validate(rubric_row["data"]), body.rubric_edits)
    except UnknownCriterion as e:
        raise HTTPException(422, f"unknown criterion id: {e}") from e
    snapshot = build_snapshot(interview, questions)
    # AMI-38: one Flash call before the candidate joins; the templates if it fails.
    opening, closing, source = await write_opening(
        snapshot["interviewer_persona"],
        snapshot["title"],
        snapshot["tags"],
        len(questions),
        greeting_name(claims),
        snapshot["questions"][0]["question"],
    )
    row = await db.insert_session(
        user,
        body.interview_id,
        snapshot,
        rubric.model_dump(mode="json"),
        opening=opening,
        closing=closing,
    )
    log.info(
        "user=%s session created id=%s interview=%s%s questions=%d edits=%d opening=%s",
        user,
        row["id"],
        body.interview_id,
        " (starter)" if interview.get("owner_id") is None else "",
        len(questions),
        len(body.rubric_edits),
        source,
    )
    return {"id": str(row["id"])}


@router.get("/sessions")
async def list_sessions(
    user: str = UserDep,
    db: Db = DbDep,
    interview_id: int | None = Query(None),
    limit: int = LimitQ,
    before: str | None = BeforeQ,
) -> list[Row]:
    """The caller's sessions, newest first: `{id, interview_id, title, status, started_at,
    ended_at, overall_score}` (overall_score null until a report exists)."""
    rows = await db.list_sessions(user, interview_id=interview_id, limit=limit, before=before)
    scores = await db.overall_scores([str(r["id"]) for r in rows])
    return [
        {
            "id": r["id"],
            "interview_id": r.get("interview_id"),
            "title": (r.get("interview_snapshot") or {}).get("title"),
            "status": r["status"],
            "started_at": r.get("started_at"),
            "ended_at": r.get("ended_at"),
            "overall_score": scores.get(str(r["id"])),
        }
        for r in rows
    ]


@router.get("/sessions/{session_id}")
async def get_session(session_id: str, user: str = UserDep, db: Db = DbDep) -> Row:
    return await _own_session(db, session_id, user)


@router.get("/sessions/{session_id}/questions")
async def get_session_questions(session_id: str, user: str = UserDep, db: Db = DbDep) -> list[Row]:
    await _own_session(db, session_id, user)
    return await db.list_session_questions(session_id)


@router.get("/sessions/{session_id}/report")
async def get_report(session_id: str, user: str = UserDep, db: Db = DbDep) -> Report:
    """The Report, plus (AMI-43, computed now) `delivery_summary` from the questions' metrics
    and `practise_next` from the caller's library."""
    session = await _own_session(db, session_id, user)
    rep = await db.get_report(session_id)
    if rep is None:
        raise HTTPException(404, "report not ready")
    rows = await db.list_session_questions(session_id)
    questions = [QuestionResult.model_validate(_question_fields(q)) for q in rows]
    analysis = with_improvement_ids(session_id, rep["analysis"] or {})  # AMI-44: stable ids
    # AMI-62: the whole library, not the newest page: with the IMG bank there are about 250
    # starters, and the oldest of them would otherwise never be suggested.
    library = await db.list_questions(user, limit=PRACTISE_LIBRARY_LIMIT)
    suggestions = practise_next(
        library,
        list((session.get("interview_snapshot") or {}).get("questions") or []),
        rows,
        list(analysis.get("improvements") or []),
    )
    tracked = await _tracking(db, user, session)
    return Report(
        interview_id=session_id,
        overall_score=rep["overall_score"],
        criteria=rep["criteria"],
        questions=questions,
        analysis=AnalysisOutput.model_validate(analysis),
        prompt_version=rep["prompt_version"],
        interview_summary=rep.get("interview_summary"),
        progress=rep.get("progress"),
        deltas=rep.get("deltas"),
        delivery_summary=delivery_summary(questions),
        practise_next=suggestions,
        tracking=tracked,
    )


async def _tracking(db: Db, user: str, session: Row) -> Row:
    """AMI-45: the report's tracking as of this session: the caller's completed sessions that
    started up to and including it (the newest 200), oldest first. Two or three queries."""
    rows = await db.recent_completed_sessions(
        user, limit=MAX_LIMIT, oldest_first=True, until=session.get("started_at")
    )
    if str(session["id"]) not in {str(r["id"]) for r in rows}:
        rows.append(session)  # not COMPLETE (yet): still the last point of its own timeline
    reports = await db.reports_for([str(r["id"]) for r in rows])
    sessions = [
        {
            "session_id": str(r["id"]),
            "ended_at": r.get("ended_at"),
            "interview_id": r.get("interview_id"),
            "title": (r.get("interview_snapshot") or {}).get("title"),
            "overall_score": (reports.get(str(r["id"])) or {}).get("overall_score"),
            "analysis": (reports.get(str(r["id"])) or {}).get("analysis") or {},
        }
        for r in rows
    ]
    out = tracking(sessions, str(session["id"]))
    log.info(
        "session=%s tracking timeline=%d improved=%d not_improved=%d new=%d",
        session["id"],
        len(out["timeline"]),
        len(out["improved"]),
        len(out["not_improved"]),
        len(out["new"]),
    )
    return out


# ---- the user's progress across every interview (AMI-44) ---------------------------------------
@router.get("/me/progress")
async def my_progress(user: str = UserDep, db: Db = DbDep) -> Row:
    """Computed at read time over the caller's newest 200 completed sessions: a timeline (oldest
    first) and the improvement threads (open first). Shape pinned in IMPLEMENTATION_PLAN.md."""
    rows = await db.recent_completed_sessions(user, limit=MAX_LIMIT, oldest_first=True)
    reports = await db.reports_for([str(r["id"]) for r in rows])
    timeline, sessions = [], []
    for r in rows:
        sid = str(r["id"])
        rep = reports.get(sid) or {}
        names = criterion_names(r.get("rubric_snapshot"))
        title = (r.get("interview_snapshot") or {}).get("title")
        timeline.append(
            {
                "session_id": sid,
                "ended_at": r.get("ended_at"),
                "interview_id": r.get("interview_id"),
                "title": title,
                "overall_score": rep.get("overall_score"),
                "criteria": [
                    {"id": cid, "name": names.get(cid, cid), "score": score}
                    for cid, score in (rep.get("criteria") or {}).items()
                ],
            }
        )
        sessions.append(
            {
                "session_id": sid,
                "ended_at": r.get("ended_at"),
                "interview_id": r.get("interview_id"),
                "title": title,
                "analysis": rep.get("analysis") or {},
            }
        )
    threads = public_threads(build_threads(sessions))
    log.info(
        "user=%s progress sessions=%d threads=%d open=%d",
        user,
        len(timeline),
        len(threads),
        sum(t["status"] == "open" for t in threads),
    )
    return {"timeline": timeline, "threads": threads}


def with_improvement_ids(session_id: str, analysis: Row) -> Row:
    """AMI-44: older reports have no improvement ids; derive the same stable ids on read."""
    imps = [
        {**imp, "id": imp.get("id") or improvement_id(session_id, i)}
        if isinstance(imp, dict)
        else imp
        for i, imp in enumerate(analysis.get("improvements") or [])
    ]
    return {**analysis, "improvements": imps}


def _question_fields(row: Row) -> Row:
    return {k: v for k, v in row.items() if k != "session_id"}


async def _own_session(db: Db, session_id: str, user: str) -> Row:
    row = await db.get_session(session_id)
    if row is None or row.get("user_id") != user:
        raise HTTPException(404, "session not found")
    return row
