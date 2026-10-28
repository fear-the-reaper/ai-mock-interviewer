Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md

# AMI-01: Backend scaffold: package, config, Makefile, test harness (2 pts, blocked by: none)

**Agent:** backend-developer · **Wave:** 1 · **Risk:** Low

## Summary

Create the `backend/` Python 3.12 package `app` with the exact module layout from the architecture document's "Project layout" section (empty modules are fine), a `Settings` class that reads every env var from the Shared Contracts, a FastAPI app skeleton with a health route, pytest/ruff/mypy configuration, a root `Makefile` with the five Definition-of-Done targets, `.env.example`, and empty stubs for `README.md`, `DECISIONS.md` and `QA_REPORT.md`. Everything later in the epic imports from here.

## Implementation Steps

1. **Create the package tree**
   - Create these files (empty or with a one-line docstring unless listed below):
     ```text
     backend/app/__init__.py
     backend/app/main.py
     backend/app/config.py
     backend/app/models.py
     backend/app/call.py
     backend/app/brain.py
     backend/app/scoring.py
     backend/app/db.py
     backend/app/routes/__init__.py
     backend/app/routes/api.py
     backend/app/routes/call.py
     backend/app/live/__init__.py
     backend/app/live/session.py
     backend/app/live/tools.py
     backend/app/live/prompt.py
     backend/app/lm/__init__.py
     backend/app/lm/client.py
     backend/app/lm/check.py
     backend/app/lm/flow.py
     backend/app/lm/grade.py
     backend/app/lm/analyze.py
     backend/app/lm/cli.py
     backend/app/lm/prompts/__init__.py
     backend/samples/.gitkeep
     backend/supabase/migrations/.gitkeep
     backend/scripts/.gitkeep
     backend/tests/__init__.py
     backend/tests/conftest.py
     backend/tests/fakes/__init__.py
     backend/tests/fakes/lm.py
     ```

2. **`backend/pyproject.toml`**
   ```toml
   [project]
   name = "app"
   version = "0.1.0"
   requires-python = ">=3.12"
   dependencies = [
     "fastapi>=0.115",
     "uvicorn[standard]>=0.30",
     "google-genai>=1.0",
     "supabase>=2.5",
     "pydantic>=2.7",
     "pydantic-settings>=2.3",
     "PyJWT>=2.8",
     "websockets>=12",
   ]

   [project.optional-dependencies]
   dev = ["pytest>=8", "pytest-asyncio>=0.23", "ruff>=0.5", "mypy>=1.10", "httpx>=0.27", "sounddevice>=0.4"]

   [tool.pytest.ini_options]
   asyncio_mode = "auto"
   testpaths = ["tests"]

   [tool.ruff]
   line-length = 100
   target-version = "py312"

   [tool.mypy]
   python_version = "3.12"
   ignore_missing_imports = true
   packages = ["app"]
   ```

3. **`backend/app/config.py`**
   ```python
   from functools import lru_cache
   from pydantic_settings import BaseSettings, SettingsConfigDict


   class Settings(BaseSettings):
       model_config = SettingsConfigDict(env_file=".env", extra="ignore")

       GOOGLE_CLOUD_PROJECT: str = ""
       GOOGLE_CLOUD_LOCATION: str = "us-central1"
       LM_MODEL: str = "gemini-flash-latest"
       LIVE_MODEL: str = "gemini-3.8-live"
       SUPABASE_URL: str = ""
       SUPABASE_SERVICE_KEY: str = ""
       SUPABASE_JWT_SECRET: str = ""
       INACTIVITY_WARN_S: float = 60
       INACTIVITY_CANCEL_S: float = 120
       VAD_SILENCE_MS: int = 2000
       LM_TIMEOUT_S: float = 30
       GRADE_TIMEOUT_S: float = 60
       LM_FAKE: bool = False


   @lru_cache
   def get_settings() -> Settings:
       return Settings()
   ```

4. **`backend/app/main.py`**
   ```python
   from fastapi import FastAPI

   app = FastAPI(title="AI Mock Interviewer")


   @app.get("/health")
   async def health() -> dict[str, str]:
       return {"status": "ok"}
   ```
   AMI-11 and AMI-16 will `include_router` the routes here; leave a comment marking the spot.

5. **`backend/tests/conftest.py`**
   ```python
   import pytest
   from app.config import get_settings


   @pytest.fixture(autouse=True)
   def _clear_settings_cache(monkeypatch):
       monkeypatch.setenv("LM_FAKE", "1")
       get_settings.cache_clear()
       yield
       get_settings.cache_clear()
   ```

6. **Root `Makefile`** (targets are the Definition of Done; later tickets fill the bodies marked TODO)
   ```make
   .PHONY: test cli dev e2e calibrate backend-install frontend-install

   backend-install:
   	cd backend && python -m pip install -e ".[dev]"

   frontend-install:
   	cd frontend && npm install

   test:
   	cd backend && python -m pytest -q
   	cd frontend && npm test --if-present

   cli:
   	cd backend && python -m app.lm.cli run --bank samples/bank.json --rubric samples/rubric.json --clips clips/

   dev:
   	cd backend && uvicorn app.main:app --reload --port 8000 & \
   	cd frontend && npm run dev -- --port 5173; wait

   e2e:
   	npx playwright test --config tests/e2e/playwright.config.ts --headed

   calibrate:
   	cd backend && CALIBRATE=1 python -m pytest -q tests/test_calibration.py
   ```
   Recipes use a literal tab.

7. **`.env.example`** at repo root, one line per env var in Shared Contracts plus the frontend `PUBLIC_*` four, with empty values and a comment each.

8. **Stubs:** `README.md` (title + "Setup: see AMI-21"), `DECISIONS.md` (title + the four pre-recorded decisions from IMPLEMENTATION_PLAN.md "Decisions pre-recorded"), `QA_REPORT.md` (title only). Add `.gitignore` for `.env`, `__pycache__`, `node_modules`, `.venv`, `clips/`.

## Files to Modify

| File | Action | Description |
|------|--------|-------------|
| `backend/pyproject.toml` | Create | Package, deps, pytest/ruff/mypy config |
| `backend/app/**` | Create | Module tree from the architecture layout |
| `backend/app/config.py` | Create | `Settings` + cached `get_settings()` |
| `backend/app/main.py` | Create | FastAPI app with `/health` |
| `backend/tests/conftest.py` | Create | Autouse fixture setting `LM_FAKE=1`, clearing cache |
| `Makefile` | Create | test / cli / dev / e2e / calibrate |
| `.env.example` | Create | All env vars |
| `README.md`, `DECISIONS.md`, `QA_REPORT.md`, `.gitignore` | Create | Stubs |

## Tests

### File: `backend/tests/test_scaffold.py`

```python
import importlib

import pytest
from httpx import ASGITransport, AsyncClient

from app.config import get_settings

MODULES = [
    "app.main", "app.config", "app.models", "app.call", "app.brain", "app.scoring", "app.db",
    "app.routes.api", "app.routes.call",
    "app.live.session", "app.live.tools", "app.live.prompt",
    "app.lm.client", "app.lm.check", "app.lm.flow", "app.lm.grade", "app.lm.analyze",
    "app.lm.cli", "app.lm.prompts",
]


@pytest.mark.parametrize("name", MODULES)
def test_module_imports(name):
    importlib.import_module(name)


def test_settings_defaults_and_env(monkeypatch):
    monkeypatch.setenv("INACTIVITY_WARN_S", "5")
    monkeypatch.setenv("INACTIVITY_CANCEL_S", "10")
    monkeypatch.setenv("LM_MODEL", "gemini-test")
    get_settings.cache_clear()
    s = get_settings()
    assert s.INACTIVITY_WARN_S == 5
    assert s.INACTIVITY_CANCEL_S == 10
    assert s.LM_MODEL == "gemini-test"
    assert s.LIVE_MODEL == "gemini-3.8-live"
    assert s.VAD_SILENCE_MS == 2000
    assert s.LM_FAKE is True  # set by conftest


async def test_health():
    from app.main import app

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        r = await c.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}
```

## Logging

Add `backend/app/log.py` (see IMPLEMENTATION_PLAN.md › Logging):

```python
import logging, os, sys

_FMT = "%(asctime)s.%(msecs)03d %(levelname)-5s [%(actor)s] %(message)s"

class _Actor(logging.LoggerAdapter):
    def process(self, msg, kwargs):
        extra = kwargs.setdefault("extra", {})
        extra["actor"] = self.extra["actor"]
        return msg, kwargs

def setup_logging(level: str | None = None) -> None:
    h = logging.StreamHandler(sys.stderr)
    h.setFormatter(logging.Formatter(_FMT, datefmt="%Y-%m-%d %H:%M:%S"))
    root = logging.getLogger()
    root.handlers[:] = [h]
    root.setLevel(level or os.environ.get("LOG_LEVEL", "INFO"))

def get_logger(actor: str) -> logging.LoggerAdapter:
    return _Actor(logging.getLogger(f"app.{actor}"), {"actor": actor})
```

`main.py` calls `setup_logging()` at import. Add a test that `get_logger("brain").info("x")` renders `[brain]` through `caplog`/a captured handler.

## Acceptance Criteria

- [ ] `cd backend && pip install -e ".[dev]"` succeeds on Python 3.12
- [ ] Every module in the architecture layout exists and imports
- [ ] `Settings` reads every env var listed in Shared Contracts with the documented defaults
- [ ] `make test` runs pytest (and frontend tests when present)
- [ ] `.env.example`, `README.md`, `DECISIONS.md`, `QA_REPORT.md`, `.gitignore` exist
- [ ] All tests passing (`make test`)
- [ ] No type errors (`cd backend && mypy app` or `ruff check`)
- [ ] `app/log.py` exists; a log line renders as `... INFO  [brain] message`
- [ ] `LOG_LEVEL=DEBUG` lowers the root level
