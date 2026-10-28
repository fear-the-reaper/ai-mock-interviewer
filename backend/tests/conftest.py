import os

import pytest
from google import genai

from app.config import get_settings

# The only real-model path in the suite: `make calibrate`, which needs the owner's explicit
# ALLOW_REAL_MODEL_CALLS=1 as well as CALIBRATE=1. Everything else cannot build a Vertex client.
REAL_CALLS = os.environ.get("CALIBRATE") == "1" and os.environ.get("ALLOW_REAL_MODEL_CALLS") == "1"


def _refuse_client(*args, **kwargs):
    raise RuntimeError(
        "tests must not reach Vertex: genai.Client is blocked (only `make calibrate` with "
        "ALLOW_REAL_MODEL_CALLS=1 may make real model calls)"
    )


@pytest.fixture(autouse=True)
def _clear_settings_cache(monkeypatch, tmp_path):
    if not REAL_CALLS:
        monkeypatch.setattr(genai, "Client", _refuse_client)
    monkeypatch.setenv("ALLOW_REAL_MODEL_CALLS", "1" if REAL_CALLS else "0")
    monkeypatch.setenv("LM_FAKE", "1")
    monkeypatch.setenv("LOG_DIR", str(tmp_path / "logs"))  # per-interview files stay in tmp
    # AMI-25: speculative Flow is on in production; tests that exercise it enable it explicitly
    # so the fake LM's queued outputs line up with the calls the other tests expect.
    monkeypatch.setenv("SPECULATIVE_FLOW", "0")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
