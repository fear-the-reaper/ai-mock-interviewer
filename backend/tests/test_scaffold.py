import importlib
import logging

import pytest
from httpx import ASGITransport, AsyncClient

from app.config import get_settings
from app.log import get_logger, setup_logging

MODULES = [
    "app.main",
    "app.config",
    "app.models",
    "app.call",
    "app.brain",
    "app.scoring",
    "app.db",
    "app.routes.api",
    "app.routes.call",
    "app.live.session",
    "app.live.tools",
    "app.live.prompt",
    "app.lm.client",
    "app.lm.check",
    "app.lm.flow",
    "app.lm.grade",
    "app.lm.analyze",
    "app.lm.cli",
    "app.lm.prompts",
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


def test_actor_logger_renders_prefix(capsys, monkeypatch):
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    setup_logging()
    assert logging.getLogger().level == logging.DEBUG
    get_logger("brain").info("hello %s", "world")
    err = capsys.readouterr().err
    assert "INFO  [brain] hello world" in err
