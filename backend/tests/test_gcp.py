"""Credential resolution must never block the event loop and must happen once."""

from __future__ import annotations

import asyncio
import time
from typing import Any

import pytest

from app import gcp


@pytest.fixture(autouse=True)
def _reset() -> Any:
    gcp.reset()
    yield
    gcp.reset()


async def test_loop_stays_responsive_and_concurrent_callers_share_one_resolution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = {"n": 0}

    def slow_resolve() -> str:
        calls["n"] += 1
        time.sleep(0.3)  # blocking, like google.auth.default()
        return "creds"

    monkeypatch.setattr(gcp, "_resolve", slow_resolve)
    ticks = {"n": 0}

    async def ticker() -> None:
        while True:
            ticks["n"] += 1
            await asyncio.sleep(0.01)

    t = asyncio.create_task(ticker())
    a, b = await asyncio.gather(gcp.credentials_async(), gcp.credentials_async())
    t.cancel()
    assert a == b == "creds"
    assert calls["n"] == 1  # the second caller waited on the first resolution
    assert ticks["n"] >= 10  # the loop kept running while the resolver blocked a thread
    assert await gcp.credentials_async() == "creds" and calls["n"] == 1  # cached
    assert gcp.shared_credentials() == "creds" and calls["n"] == 1  # sync path reuses it


def test_sync_path_resolves_and_caches(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"n": 0}

    def resolve() -> str:
        calls["n"] += 1
        return "c"

    monkeypatch.setattr(gcp, "_resolve", resolve)
    assert gcp.shared_credentials() == "c" and gcp.shared_credentials() == "c"
    assert calls["n"] == 1


async def test_failed_resolution_is_cached_as_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gcp, "_resolve", lambda: None)
    assert await gcp.credentials_async() is None
    assert await gcp.warm_credentials() is None


def test_resolve_prefers_the_adc_file_over_gcloud(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """A hung gcloud must not stall the server: with an ADC file present, no subprocess runs."""
    import json

    adc = tmp_path / "application_default_credentials.json"
    adc.write_text(
        json.dumps(
            {
                "type": "authorized_user",
                "client_id": "fake-id",
                "client_secret": "fake",
                "refresh_token": "fake-rt",
            }
        )
    )
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", str(adc))
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "proj-x")
    from app.config import get_settings

    get_settings.cache_clear()
    import google.auth

    def boom(*a, **k):  # the gcloud-backed path must not be used
        raise AssertionError("google.auth.default() called")

    monkeypatch.setattr(google.auth, "default", boom)
    creds = gcp._resolve()
    assert creds is not None and creds.quota_project_id == "proj-x"
    get_settings.cache_clear()
