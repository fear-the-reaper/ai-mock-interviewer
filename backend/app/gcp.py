"""Shared Google Cloud credentials for the Flash client and the Live client.

The ~20 s "cold start" seen on the first model call and on every Live connect is google-auth
resolving Application Default Credentials and fetching a token (see DECISIONS.md). Resolving
once and handing the same object to both `genai.Client`s removes it.

Resolution must never block the event loop: `credentials_async()` runs it in a thread behind a
lock, so a WebSocket that connects before the startup warm-up has cached the credentials awaits
the same in-flight resolution. The sync `shared_credentials()` stays for the CLI / mic client.
"""

from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path
from typing import Any

from app.config import get_settings
from app.log import get_logger

log = get_logger("lm")
SCOPES = ["https://www.googleapis.com/auth/cloud-platform"]

_cached: Any | None = None
_resolved = False
_lock: asyncio.Lock | None = None


def adc_file() -> Path | None:
    """The gcloud Application Default Credentials file, if present (honours the SDK's env vars)."""
    explicit = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
    if explicit:
        p = Path(explicit)
        return p if p.is_file() else None
    cfg = os.environ.get("CLOUDSDK_CONFIG") or str(Path.home() / ".config" / "gcloud")
    p = Path(cfg) / "application_default_credentials.json"
    return p if p.is_file() else None


def _resolve() -> Any | None:
    """Blocking credential resolution. Patched in tests.

    Prefers loading the ADC file directly: `google.auth.default()` shells out to `gcloud` to
    discover the project, and a hung gcloud (seen 2026-10-22: even `gcloud --version` stalled)
    then blocks every Live connect and Flash call for 40 s+. The file path needs no subprocess.
    """
    quota = get_settings().GOOGLE_CLOUD_PROJECT or None
    try:
        import google.auth

        path = adc_file()
        if path is not None:
            creds, _ = google.auth.load_credentials_from_file(str(path), scopes=SCOPES)
            if quota and hasattr(creds, "with_quota_project"):
                creds = creds.with_quota_project(quota)
            log.info("credentials loaded from %s (no gcloud subprocess)", path)
            return creds
        creds, _ = google.auth.default(scopes=SCOPES, quota_project_id=quota)
        return creds
    except Exception as exc:  # noqa: BLE001  no ADC here: the SDK will report it on first use
        log.warning("shared credentials unavailable (%s); clients resolve their own", exc)
        return None


def _store(creds: Any | None) -> Any | None:
    global _cached, _resolved
    _cached, _resolved = creds, True
    return creds


def reset() -> None:
    """Forget the cached credentials (tests)."""
    global _cached, _resolved, _lock
    _cached, _resolved, _lock = None, False, None


def shared_credentials() -> Any | None:
    """Sync path (CLI, mic client): cached credentials, resolving on this thread if needed."""
    if _resolved:
        return _cached
    return _store(_resolve())


async def credentials_async() -> Any | None:
    """Async path (server): cached credentials, resolved once in a thread; concurrent callers
    wait on the same resolution instead of each blocking the loop."""
    global _lock
    if _resolved:
        return _cached
    if _lock is None:
        _lock = asyncio.Lock()
    async with _lock:
        if _resolved:
            return _cached
        t0 = time.perf_counter()
        creds = await asyncio.to_thread(_resolve)
        log.info("credentials resolved off the loop in %dms", (time.perf_counter() - t0) * 1000)
        return _store(creds)


async def warm_credentials() -> float | None:
    """Resolve and fetch the first access token off the event loop. ms taken, None if no ADC."""
    t0 = time.perf_counter()
    creds = await credentials_async()
    if creds is None:
        return None
    from google.auth.transport.requests import Request

    await asyncio.to_thread(creds.refresh, Request())
    return (time.perf_counter() - t0) * 1000
