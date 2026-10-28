Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md

# AMI-16: REST routes (banks, rubrics, interviews, reports) + interview persistence hooks (5 pts, blocked by: AMI-14, AMI-15)

**Agent:** backend-developer · **Wave:** 7 · **Risk:** Medium

## Summary

`app/routes/api.py` under `/api`, Bearer Supabase JWT on every route:

| Method | Path | Body → Result |
|---|---|---|
| GET | `/api/banks` | → `[{id, data, created_at}]` (own) |
| POST | `/api/banks` | `QuestionBank` JSON (validated) → `201 {id, data, created_at}` |
| DELETE | `/api/banks/{id}` | → `204` / `404` |
| GET/POST/DELETE | `/api/rubrics`, `/api/rubrics/{id}` | same, `Rubric` |
| POST | `/api/interviews` | `{bank_id, rubric_id, rubric_edits?}` → `201 {id}`; copies bank and rubric onto the row as snapshots, with edits applied and validated |
| GET | `/api/interviews` | → own interviews (id, status, title, dates) |
| GET | `/api/interviews/{id}` | → row (own only) |
| GET | `/api/interviews/{id}/report` | → `Report` JSON; `404` until a report row exists |

Also `DbHooks` (persistence at the three write points) wired into the WebSocket route's default loop factory, so a real interview writes the interview row at start (REST), each `interview_questions` row as grading lands, and `reports` + final status at the end.

## Implementation Steps

1. **Auth dependency** — `backend/app/routes/deps.py`

   ```python
   from fastapi import Depends, HTTPException
   from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

   from app.auth import AuthError, verify_jwt
   from app.config import Settings, get_settings

   _bearer = HTTPBearer(auto_error=False)


   async def current_user_id(creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
                             settings: Settings = Depends(get_settings)) -> str:
       if creds is None:
           raise HTTPException(401, "missing bearer token")
       try:
           return verify_jwt(creds.credentials, settings.SUPABASE_JWT_SECRET)["sub"]
       except AuthError as e:
           raise HTTPException(401, f"invalid token: {e}") from e
   ```

2. **Rubric edits** — `backend/app/rubric_edits.py`

   ```python
   from __future__ import annotations

   from pydantic import BaseModel, Field

   from app.models import Criterion, Rubric


   class CriterionEdit(BaseModel):
       id: str
       name: str | None = None
       description: str | None = None
       weight: float | None = Field(default=None, gt=0)


   class UnknownCriterion(ValueError):
       pass


   def apply_rubric_edits(rubric: Rubric, edits: list[CriterionEdit]) -> Rubric:
       """Step-2 edits change names, descriptions and weights only; ids and the set of criteria stay."""
       by_id = {c.id: c for c in rubric.criteria}
       for e in edits:
           if e.id not in by_id:
               raise UnknownCriterion(e.id)
           c = by_id[e.id]
           by_id[e.id] = Criterion(id=c.id, name=e.name or c.name, weight=e.weight or c.weight,
                                   description=e.description or c.description)
       return Rubric.model_validate({"title": rubric.title, "criteria": [by_id[c.id].model_dump() for c in rubric.criteria]})
   ```

3. **Routes** — `backend/app/routes/api.py`

   ```python
   from __future__ import annotations

   from typing import Any

   from fastapi import APIRouter, Depends, HTTPException, Response
   from pydantic import BaseModel, ValidationError

   from app.db import Db, get_db
   from app.models import QuestionBank, QuestionResult, Report, Rubric
   from app.routes.deps import current_user_id
   from app.rubric_edits import CriterionEdit, UnknownCriterion, apply_rubric_edits

   router = APIRouter(prefix="/api")


   # ---- banks -------------------------------------------------------------------
   @router.get("/banks")
   async def list_banks(user: str = Depends(current_user_id), db: Db = Depends(get_db)) -> list[dict[str, Any]]:
       return await db.list_banks(user)


   @router.post("/banks", status_code=201)
   async def create_bank(bank: QuestionBank, user: str = Depends(current_user_id),
                         db: Db = Depends(get_db)) -> dict[str, Any]:
       return await db.insert_bank(user, bank.model_dump(mode="json"))


   @router.delete("/banks/{bank_id}", status_code=204)
   async def delete_bank(bank_id: str, user: str = Depends(current_user_id), db: Db = Depends(get_db)) -> Response:
       if not await db.delete_bank(bank_id, user):
           raise HTTPException(404, "bank not found")
       return Response(status_code=204)


   # ---- rubrics -----------------------------------------------------------------
   @router.get("/rubrics")
   async def list_rubrics(user: str = Depends(current_user_id), db: Db = Depends(get_db)) -> list[dict[str, Any]]:
       return await db.list_rubrics(user)


   @router.post("/rubrics", status_code=201)
   async def create_rubric(rubric: Rubric, user: str = Depends(current_user_id),
                           db: Db = Depends(get_db)) -> dict[str, Any]:
       return await db.insert_rubric(user, rubric.model_dump(mode="json"))


   @router.delete("/rubrics/{rubric_id}", status_code=204)
   async def delete_rubric(rubric_id: str, user: str = Depends(current_user_id), db: Db = Depends(get_db)) -> Response:
       if not await db.delete_rubric(rubric_id, user):
           raise HTTPException(404, "rubric not found")
       return Response(status_code=204)


   # ---- interviews --------------------------------------------------------------
   class CreateInterview(BaseModel):
       bank_id: str
       rubric_id: str
       rubric_edits: list[CriterionEdit] = []


   @router.post("/interviews", status_code=201)
   async def create_interview(body: CreateInterview, user: str = Depends(current_user_id),
                              db: Db = Depends(get_db)) -> dict[str, str]:
       bank_row = await db.get_bank(body.bank_id, user)
       rubric_row = await db.get_rubric(body.rubric_id, user)
       if bank_row is None or rubric_row is None:
           raise HTTPException(404, "bank or rubric not found")
       bank = QuestionBank.model_validate(bank_row["data"])
       try:
           rubric = apply_rubric_edits(Rubric.model_validate(rubric_row["data"]), body.rubric_edits)
       except UnknownCriterion as e:
           raise HTTPException(422, f"unknown criterion id: {e}") from e
       except ValidationError as e:
           raise HTTPException(422, str(e)) from e
       row = await db.insert_interview(user, bank.model_dump(mode="json"), rubric.model_dump(mode="json"))
       return {"id": row["id"]}


   @router.get("/interviews")
   async def list_interviews(user: str = Depends(current_user_id), db: Db = Depends(get_db)) -> list[dict[str, Any]]:
       rows = await db.list_interviews(user)
       return [{"id": r["id"], "status": r["status"], "title": r["bank_snapshot"]["title"],
                "started_at": r["started_at"], "ended_at": r.get("ended_at")} for r in rows]


   @router.get("/interviews/{interview_id}")
   async def get_interview(interview_id: str, user: str = Depends(current_user_id),
                           db: Db = Depends(get_db)) -> dict[str, Any]:
       row = await _own_interview(db, interview_id, user)
       return row


   @router.get("/interviews/{interview_id}/report")
   async def get_report(interview_id: str, user: str = Depends(current_user_id),
                        db: Db = Depends(get_db)) -> Report:
       await _own_interview(db, interview_id, user)
       rep = await db.get_report(interview_id)
       if rep is None:
           raise HTTPException(404, "report not ready")
       questions = [QuestionResult.model_validate(q) for q in await db.list_questions(interview_id)]
       return Report(interview_id=interview_id, overall_score=rep["overall_score"], criteria=rep["criteria"],
                     questions=questions, analysis=rep["analysis"], prompt_version=rep["prompt_version"])


   async def _own_interview(db: Db, interview_id: str, user: str) -> dict[str, Any]:
       row = await db.get_interview(interview_id)
       if row is None or row["user_id"] != user:
           raise HTTPException(404, "interview not found")
       return row
   ```

   Mount in `main.py`: `app.include_router(api_router)`. Add CORS for `PUBLIC_API_URL`'s origin counterpart (frontend dev origin `http://localhost:5173`) via `CORSMiddleware`, allowing the `Authorization` header.

4. **Persistence hooks** — add to `backend/app/hooks.py`

   ```python
   class DbHooks:
       def __init__(self, db: Db) -> None:
           self.db = db

       async def on_status(self, interview_id: str, status: str, *, ended: bool = False) -> None:
           await self.db.set_status(interview_id, status, ended=ended)

       async def on_question_graded(self, interview_id: str, result: QuestionResult) -> None:
           await self.db.upsert_question(interview_id, result)

       async def on_report(self, report: Report) -> None:
           await self.db.insert_report(report)
   ```

   For a `CANCELLED`/`ABORTED` ending `Brain.abandon` still calls `on_question_graded` for each grade that lands, so partial results are saved; the report row is written only for `COMPLETE`. `GET …/report` therefore 404s for cancelled interviews; the frontend's cancellation screen (AMI-13/AMI-18) shows the per-question rows via `GET /api/interviews/{id}` + a small `GET /api/interviews/{id}/questions` endpoint — add it:

   ```python
   @router.get("/interviews/{interview_id}/questions")
   async def get_questions(interview_id: str, user: str = Depends(current_user_id),
                           db: Db = Depends(get_db)) -> list[dict[str, Any]]:
       await _own_interview(db, interview_id, user)
       return await db.list_questions(interview_id)
   ```

5. **Wire hooks into the WebSocket route** — `backend/app/routes/call.py`

   ```python
   def get_call_deps(db: Db = Depends(get_db)) -> CallDeps:
       def make_loop(call, bridge, interview, settings):
           from app.brain import Brain, InterviewLoop
           from app.hooks import DbHooks
           bank = QuestionBank.model_validate(interview["bank_snapshot"])
           rubric = Rubric.model_validate(interview["rubric_snapshot"])
           return InterviewLoop(call, bridge, Brain(bank, rubric), hooks=DbHooks(db))
       return CallDeps(make_bridge=lambda call, s: LiveBridge(call, s), make_loop=make_loop)
   ```

6. **Test helper** — `backend/tests/fakes/api.py`: `make_app(db: Db) -> FastAPI` mounting the api router with `get_db` overridden; `auth(user)` returning `{"Authorization": f"Bearer {make_token(user)}"}` using `tests/test_auth.make_token`.

## Files to Modify

| File | Action | Description |
|------|--------|-------------|
| `backend/app/routes/deps.py` | Create | `current_user_id` |
| `backend/app/rubric_edits.py` | Create | `CriterionEdit`, `apply_rubric_edits` |
| `backend/app/routes/api.py` | Create | REST routes |
| `backend/app/hooks.py` | Modify | `DbHooks` |
| `backend/app/routes/call.py` | Modify | hooks in default loop factory |
| `backend/app/main.py` | Modify | mount `/api`, CORS |
| `backend/tests/fakes/api.py` | Create | app factory + auth header helper |
| `backend/tests/test_rubric_edits.py` | Create | edit rules |
| `backend/tests/test_api.py` | Create | route tests |
| `backend/tests/test_db_hooks.py` | Create | hooks write the right rows |
| `README.md` | Modify | REST table |

## Tests

### File: `backend/tests/test_rubric_edits.py`

```python
import pytest
from pydantic import ValidationError

from app.models import Rubric
from app.rubric_edits import CriterionEdit, UnknownCriterion, apply_rubric_edits

R = Rubric.model_validate({"title": "R", "criteria": [
    {"id": "depth", "name": "Depth", "weight": 2, "description": "d"},
    {"id": "clarity", "name": "Clarity", "weight": 1, "description": "c"}]})


def test_edits_change_name_description_weight_only() -> None:
    out = apply_rubric_edits(R, [CriterionEdit(id="depth", weight=3, description="deeper")])
    assert [c.id for c in out.criteria] == ["depth", "clarity"]
    assert out.criteria[0].weight == 3 and out.criteria[0].description == "deeper" and out.criteria[0].name == "Depth"
    assert out.criteria[1].weight == 1
    assert R.criteria[0].weight == 2                       # original untouched


def test_unknown_id_rejected() -> None:
    with pytest.raises(UnknownCriterion):
        apply_rubric_edits(R, [CriterionEdit(id="nope", weight=1)])


def test_non_positive_weight_rejected() -> None:
    with pytest.raises(ValidationError):
        CriterionEdit(id="depth", weight=0)
```

### File: `backend/tests/fakes/api.py`

```python
from fastapi import FastAPI

from app.config import get_settings
from app.db import Db, get_db
from app.routes.api import router
from tests.test_auth import make_token


def make_app(db: Db) -> FastAPI:
    get_settings.cache_clear()
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    return app


def auth(user: str = "user-1") -> dict[str, str]:
    return {"Authorization": f"Bearer {make_token(user)}"}
```

### File: `backend/tests/test_api.py`

```python
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.db import Db
from app.models import AnalysisOutput, CriterionScore, GradeOutput, QuestionResult, Report
from tests.fakes.api import auth, make_app
from tests.fakes.supabase import FakeSupabase
from tests.test_auth import SECRET

BANK: dict[str, Any] = {"title": "Backend", "greeting": "Hi.", "closing": "Bye.",
                        "questions": [{"id": "q1", "text": "Q1?", "key_points": ["a"]},
                                      {"id": "q2", "text": "Q2?", "key_points": ["b"]}]}
RUBRIC: dict[str, Any] = {"title": "R", "criteria": [
    {"id": "depth", "name": "Depth", "weight": 2, "description": "d"},
    {"id": "clarity", "name": "Clarity", "weight": 1, "description": "c"}]}


@pytest.fixture
def db() -> Db:
    return Db(FakeSupabase())


@pytest.fixture
def client(db: Db, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    for k, v in {"GOOGLE_CLOUD_PROJECT": "p", "GOOGLE_CLOUD_LOCATION": "l", "LM_MODEL": "m",
                 "SUPABASE_URL": "http://x", "SUPABASE_SERVICE_KEY": "k", "SUPABASE_JWT_SECRET": SECRET}.items():
        monkeypatch.setenv(k, v)
    return TestClient(make_app(db))


def test_requires_bearer(client: TestClient) -> None:
    assert client.get("/api/banks").status_code == 401
    assert client.get("/api/banks", headers={"Authorization": "Bearer nope"}).status_code == 401


def test_bank_crud_scoped_to_user(client: TestClient) -> None:
    r = client.post("/api/banks", json=BANK, headers=auth("user-1"))
    assert r.status_code == 201 and r.json()["data"]["title"] == "Backend"
    bank_id = r.json()["id"]
    assert [b["id"] for b in client.get("/api/banks", headers=auth("user-1")).json()] == [bank_id]
    assert client.get("/api/banks", headers=auth("user-2")).json() == []
    assert client.delete(f"/api/banks/{bank_id}", headers=auth("user-2")).status_code == 404
    assert client.delete(f"/api/banks/{bank_id}", headers=auth("user-1")).status_code == 204


def test_invalid_bank_rejected(client: TestClient) -> None:
    bad = {**BANK, "questions": [{"id": "q1", "text": "a", "key_points": []}, {"id": "q1", "text": "b", "key_points": []}]}
    assert client.post("/api/banks", json=bad, headers=auth()).status_code == 422
    assert client.post("/api/banks", json={**BANK, "questions": []}, headers=auth()).status_code == 422


def test_rubric_crud(client: TestClient) -> None:
    r = client.post("/api/rubrics", json=RUBRIC, headers=auth())
    assert r.status_code == 201
    assert client.post("/api/rubrics", json={**RUBRIC, "criteria": [{**RUBRIC["criteria"][0], "weight": 0}]},
                       headers=auth()).status_code == 422
    assert len(client.get("/api/rubrics", headers=auth()).json()) == 1


def _setup(client: TestClient) -> tuple[str, str]:
    b = client.post("/api/banks", json=BANK, headers=auth()).json()["id"]
    r = client.post("/api/rubrics", json=RUBRIC, headers=auth()).json()["id"]
    return b, r


def test_create_interview_snapshots_with_edits(client: TestClient) -> None:
    b, r = _setup(client)
    res = client.post("/api/interviews", headers=auth(), json={
        "bank_id": b, "rubric_id": r,
        "rubric_edits": [{"id": "clarity", "weight": 3, "name": "Communication"}]})
    assert res.status_code == 201
    iid = res.json()["id"]
    row = client.get(f"/api/interviews/{iid}", headers=auth()).json()
    assert row["status"] == "IN_PROGRESS"
    assert row["bank_snapshot"] == BANK
    crit = {c["id"]: c for c in row["rubric_snapshot"]["criteria"]}
    assert crit["clarity"]["weight"] == 3 and crit["clarity"]["name"] == "Communication"
    assert crit["depth"]["weight"] == 2
    listed = client.get("/api/interviews", headers=auth()).json()
    assert listed[0]["id"] == iid and listed[0]["title"] == "Backend"


def test_create_interview_rejects_bad_edits_and_foreign_bank(client: TestClient) -> None:
    b, r = _setup(client)
    assert client.post("/api/interviews", headers=auth(), json={
        "bank_id": b, "rubric_id": r, "rubric_edits": [{"id": "nope", "weight": 1}]}).status_code == 422
    assert client.post("/api/interviews", headers=auth(), json={
        "bank_id": b, "rubric_id": r, "rubric_edits": [{"id": "depth", "weight": -1}]}).status_code == 422
    assert client.post("/api/interviews", headers=auth("user-2"), json={"bank_id": b, "rubric_id": r}).status_code == 404


def test_other_users_interview_is_404(client: TestClient) -> None:
    b, r = _setup(client)
    iid = client.post("/api/interviews", headers=auth(), json={"bank_id": b, "rubric_id": r}).json()["id"]
    assert client.get(f"/api/interviews/{iid}", headers=auth("user-2")).status_code == 404
    assert client.get(f"/api/interviews/{iid}/report", headers=auth("user-2")).status_code == 404


async def test_report_404_until_written_then_full_shape(client: TestClient, db: Db) -> None:
    b, r = _setup(client)
    iid = client.post("/api/interviews", headers=auth(), json={"bank_id": b, "rubric_id": r}).json()["id"]
    assert client.get(f"/api/interviews/{iid}/report", headers=auth()).status_code == 404
    grade = GradeOutput(transcript="token bucket per key", criteria=[
        CriterionScore(id="depth", score=3, evidence=["token bucket"], reason="r"),
        CriterionScore(id="clarity", score=4, evidence=[], reason="r")],
        covered_points=["a"], missed_points=[], should_have_said=["x"], avoid_saying=[])
    q = QuestionResult(position=1, question_id="q1", asked_text="Q1 as heard?", followups=["Why?"], result=grade,
                       score=3.33, metrics=None, status="graded", prompt_version="grade-v1")
    await db.upsert_question(iid, q)
    await db.upsert_question(iid, QuestionResult(position=2, question_id="q2", asked_text="Q2?", followups=[],
                                                  result=None, score=1.0, metrics=None, status="no_answer",
                                                  prompt_version="grade-v1"))
    await db.insert_report(Report(interview_id=iid, overall_score=2.17, criteria={"depth": 2.0, "clarity": 2.5},
                                  questions=[], analysis=AnalysisOutput(summary="s", strengths=[], improvements=[],
                                                                        say_more=[], avoid_saying=[]),
                                  prompt_version="analyze-v1"))
    await db.set_status(iid, "COMPLETE", ended=True)
    rep = client.get(f"/api/interviews/{iid}/report", headers=auth()).json()
    assert rep["interview_id"] == iid and rep["overall_score"] == 2.17
    assert rep["criteria"] == {"depth": 2.0, "clarity": 2.5}
    assert [q["position"] for q in rep["questions"]] == [1, 2]
    assert rep["questions"][0]["result"]["transcript"] == "token bucket per key"
    assert rep["questions"][1]["status"] == "no_answer"
    assert rep["analysis"]["summary"] == "s"
    qs = client.get(f"/api/interviews/{iid}/questions", headers=auth()).json()
    assert len(qs) == 2
```

### File: `backend/tests/test_db_hooks.py`

```python
from app.db import Db
from app.hooks import DbHooks
from app.models import AnalysisOutput, QuestionResult, Report
from tests.fakes.supabase import FakeSupabase


async def test_hooks_hit_the_three_write_points() -> None:
    db = Db(FakeSupabase())
    iv = await db.insert_interview("u1", {"title": "t"}, {"title": "r"})          # write point 1 (REST)
    hooks = DbHooks(db)
    await hooks.on_question_graded(iv["id"], QuestionResult(                       # write point 2
        position=1, question_id="q1", asked_text="Q?", followups=[], result=None, score=1.0,
        metrics=None, status="no_answer", prompt_version="grade-v1"))
    await hooks.on_status(iv["id"], "ANALYZING")
    await hooks.on_report(Report(interview_id=iv["id"], overall_score=1.0, criteria={},                 # write point 3
                                 questions=[], analysis=AnalysisOutput(summary="", strengths=[], improvements=[],
                                                                       say_more=[], avoid_saying=[]),
                                 prompt_version="analyze-v1"))
    await hooks.on_status(iv["id"], "COMPLETE", ended=True)
    row = await db.get_interview(iv["id"])
    assert row["status"] == "COMPLETE" and row["ended_at"]
    assert len(await db.list_questions(iv["id"])) == 1
    assert (await db.get_report(iv["id"]))["prompt_version"] == "analyze-v1"
```

## Acceptance Criteria

- [ ] All routes in the table exist under `/api`, require a valid Supabase JWT, and scope rows to the caller
- [ ] Bank/rubric uploads are validated by the Pydantic models (422 on invalid)
- [ ] `POST /api/interviews` copies bank and rubric snapshots; rubric edits applied, validated, unknown ids → 422
- [ ] `GET /api/interviews/{id}/report` returns the `Report` shape with per-question rows; 404 until written
- [ ] `DbHooks` writes status, graded questions and the report; wired into the WebSocket default loop factory
- [ ] CORS allows the frontend dev origin with the `Authorization` header
- [ ] All tests passing (`make test`)
- [ ] No type errors (`cd backend && mypy app` or `ruff check`)
