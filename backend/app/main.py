import asyncio
import contextlib
from collections.abc import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.http_log import HttpLogMiddleware
from app.lm import client as lm_client
from app.log import get_logger, setup_logging
from app.netconfig import cors_origins, is_production, startup_checks

setup_logging()
# AMI-53: refuse unsafe production settings and bad CORS / ICE values before serving anything;
# log the effective values (origins and ICE hosts only, never credentials).
_settings = get_settings()
for _line in startup_checks(_settings):
    get_logger("app").info("%s", _line)


@contextlib.asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    # Warm the model path in the background so the server binds at once and the first
    # Check/Flow of the process does not pay the ~25 s cold start.
    task = asyncio.create_task(lm_client.warm_up(), name="lm-warm-up")
    try:
        yield
    finally:
        if not task.done():
            task.cancel()
            with contextlib.suppress(BaseException):
                await task


# Production serves no interactive API docs (the frontend is the only client).
_docs = not is_production(_settings)
app = FastAPI(
    title="AI Mock Interviewer",
    lifespan=lifespan,
    docs_url="/docs" if _docs else None,
    redoc_url="/redoc" if _docs else None,
    openapi_url="/openapi.json" if _docs else None,
)

# CORS_ORIGINS (default: the SvelteKit dev origin on 5173); the Authorization header carries the
# Supabase JWT, so no cookies and no allow_credentials.
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins(_settings),
    allow_methods=["*"],
    allow_headers=["Authorization", "Content-Type"],
)

# AMI-56: one [http] line per request; added last, so it is outermost and sees every response
# (CORS preflights included).
app.add_middleware(HttpLogMiddleware)

from app.routes.api import router as api_router  # noqa: E402
from app.routes.call import router as call_router  # noqa: E402
from app.routes.client_logs import router as client_logs_router  # noqa: E402

app.include_router(api_router)
app.include_router(call_router)
app.include_router(client_logs_router)

from app.db import DbNotConfigured  # noqa: E402


@app.exception_handler(DbNotConfigured)
async def _db_not_configured(_: Request, exc: DbNotConfigured) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": str(exc)})


if _settings.DEV_ROOM:
    from app.routes.dev import router as dev_router

    app.include_router(dev_router)
    get_logger("ws").info("DEV_ROOM=1: /dev page and /ws/dev socket enabled (no auth)")


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
