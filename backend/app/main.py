import asyncio
import contextlib
from collections.abc import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.lm import client as lm_client
from app.log import get_logger, setup_logging

setup_logging()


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


app = FastAPI(title="AI Mock Interviewer", lifespan=lifespan)

# Frontend dev origin (SvelteKit on 5173); the Authorization header carries the Supabase JWT.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["Authorization", "Content-Type"],
)

from app.routes.api import router as api_router  # noqa: E402
from app.routes.call import router as call_router  # noqa: E402

app.include_router(api_router)
app.include_router(call_router)

from app.db import DbNotConfigured  # noqa: E402


@app.exception_handler(DbNotConfigured)
async def _db_not_configured(_: Request, exc: DbNotConfigured) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": str(exc)})


if get_settings().DEV_ROOM:
    from app.routes.dev import router as dev_router

    app.include_router(dev_router)
    get_logger("ws").info("DEV_ROOM=1: /dev page and /ws/dev socket enabled (no auth)")


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
