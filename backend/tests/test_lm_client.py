import asyncio
import io
import logging
import wave

import pytest

from app.config import get_settings
from app.lm import client as lm
from app.lm.prompts import VERSIONS
from app.lm.prompts import analyze as p_analyze
from app.lm.prompts import check as p_check
from app.lm.prompts import flow as p_flow
from app.lm.prompts import grade as p_grade
from app.models import CheckOutput, FlowOutput
from tests.fakes import lm as fake


@pytest.fixture(autouse=True)
def _reset():
    fake.reset()
    yield
    fake.reset()


def _async_client(cls):
    async def get():
        return cls()

    return get


def test_audio_part_wraps_pcm_as_wav():
    pcm = b"\x00\x01" * 1600  # 0.1 s at 16 kHz
    wav = lm.AudioPart(pcm).to_wav()
    with wave.open(io.BytesIO(wav)) as w:
        assert w.getnchannels() == 1
        assert w.getsampwidth() == 2
        assert w.getframerate() == 16000
        assert w.getnframes() == 1600


async def test_fake_returns_default_and_records_call():
    out = await lm.call("sys", ["hello", lm.AudioPart(b"\x00" * 32)], CheckOutput, 0.2)
    assert isinstance(out, CheckOutput)
    assert fake.calls[0]["schema"] == "CheckOutput"
    assert fake.calls[0]["temperature"] == 0.2


async def test_fake_returns_pushed_value_in_order():
    fake.push(FlowOutput(say="first"))
    fake.push(FlowOutput(say="second"))
    assert (await lm.call("s", [], FlowOutput, 0.2)).say == "first"
    assert (await lm.call("s", [], FlowOutput, 0.2)).say == "second"
    assert (await lm.call("s", [], FlowOutput, 0.2)).say.startswith("Okay.")


async def test_call_timed_returns_timing_and_logs_start_ok(caplog):
    caplog.set_level(logging.INFO, logger="app.lm")
    out, t = await lm.call_timed("s", ["x", lm.AudioPart(b"\x00" * 32000)], FlowOutput, 0.2)
    assert isinstance(out, FlowOutput)
    assert t.attempts == 1 and t.ms >= 0 and t.audio_s == 1.0
    msgs = [r.getMessage() for r in caplog.records]
    assert any(m.startswith("FlowOutput attempt=1 start") and "audio=1.0s" in m for m in msgs)
    assert any(m.startswith("FlowOutput attempt=1 ok") for m in msgs)


async def test_real_path_retries_then_raises(monkeypatch, caplog):
    caplog.set_level(logging.WARNING, logger="app.lm")
    monkeypatch.setenv("LM_FAKE", "0")
    monkeypatch.setenv("LM_TIMEOUT_S", "0.05")
    get_settings.cache_clear()
    monkeypatch.setattr(asyncio, "sleep", _fast_sleep)
    attempts = 0

    class Models:
        async def generate_content(self, **kw):
            nonlocal attempts
            attempts += 1
            await _real_sleep(1)  # exceeds timeout

    class Client:
        aio = type("Aio", (), {"models": Models()})()

    monkeypatch.setattr(lm, "_get_client", _async_client(Client))
    with pytest.raises(lm.LMError):
        await lm.call("s", ["x"], FlowOutput, 0.2, retries=2)
    assert attempts == 3
    fails = [r for r in caplog.records if "fail" in r.getMessage()]
    assert len(fails) == 3


async def test_real_path_succeeds_after_one_failure(monkeypatch):
    monkeypatch.setenv("LM_FAKE", "0")
    get_settings.cache_clear()
    monkeypatch.setattr(asyncio, "sleep", _fast_sleep)
    attempts = 0

    class Resp:
        text = '{"say": "ok"}'

    class Models:
        async def generate_content(self, **kw):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise RuntimeError("boom")
            return Resp()

    class Client:
        aio = type("Aio", (), {"models": Models()})()

    monkeypatch.setattr(lm, "_get_client", _async_client(Client))
    out, t = await lm.call_timed("s", ["x"], FlowOutput, 0.2)
    assert out.say == "ok" and attempts == 2 and t.attempts == 2


async def test_invalid_json_counts_as_failure(monkeypatch):
    monkeypatch.setenv("LM_FAKE", "0")
    get_settings.cache_clear()

    class Resp:
        text = '{"nope": 1}'

    class Models:
        async def generate_content(self, **kw):
            return Resp()

    class Client:
        aio = type("Aio", (), {"models": Models()})()

    monkeypatch.setattr(lm, "_get_client", _async_client(Client))
    with pytest.raises(lm.LMError):
        await lm.call("s", ["x"], CheckOutput, 0.2, retries=0)


def test_prompt_versions_present():
    assert VERSIONS == {
        "check": "check-v1",
        "check_text": "check-v2-text",
        "flow": "flow-v1",
        "flow_text": "flow-v2-text",
        "flow_text_v3": "flow-v3-text",
        "flow_v4": "flow-v4",
        "flow_v41": "flow-v4.1",
        "flow_v5": "flow-v5",
        "check_v4": "check-v4",
        "check_text_v4": "check-v4-text",
        "opening": "opening-v1",
        "grade_categories": "grade-v1.1",
        "check_v3": "check-v3",
        "check_text_v3": "check-v3-text",
        "intro": "intro-v1",
        "analyze_v2": "analyze-v2.1",
        "analyze_v3": "analyze-v3",
        "analyze_v4": "analyze-v4",
        "analyze_v5": "analyze-v5",
        "analyze_v6": "analyze-v6",
        "grade": "grade-v1",
        "analyze": "analyze-v1",
    }
    for m in (p_check, p_flow, p_grade, p_analyze):
        assert m.SYSTEM.strip()


def test_check_prompt_verbatim_fragments():
    assert 'Set "relevant":' in p_check.SYSTEM
    assert "One spoken sentence, under 25 words, neutral tone." in p_check.SYSTEM
    u = p_check.user("How would you design a rate limiter?", ["Token bucket"], [], 1)
    assert "Key points a strong answer covers (private, never reveal):\n- Token bucket" in u
    assert "Follow-ups already asked on this question: none" in u
    assert "Follow-ups left: 1" in u


def test_flow_prompt_verbatim_fragments():
    assert "Acknowledge the previous answer in at most four neutral words" in p_flow.SYSTEM
    before, after = p_flow.user("Backend", ["Q1 text"], [], "Q1 text", "Q2 text")
    assert "Questions asked so far:\n1. Q1 text" in before
    assert "Earlier answers (transcripts, may lag by one question):\nnone yet" in before
    assert after.strip() == "Next question to ask (keep its meaning): Q2 text"


_real_sleep = asyncio.sleep


async def _fast_sleep(_s: float) -> None:
    await _real_sleep(0)


async def test_warm_up_is_a_no_op_under_fake(caplog):
    import logging

    from app.lm import client as c

    with caplog.at_level(logging.INFO, logger="app.lm"):
        assert await c.warm_up() is False
    assert any("warm-up skipped" in r.message for r in caplog.records)


async def test_warm_up_failure_is_swallowed(monkeypatch, caplog):
    import logging

    from app.config import get_settings
    from app.lm import client as c

    monkeypatch.setenv("LM_FAKE", "0")
    get_settings.cache_clear()

    async def boom() -> None:
        raise RuntimeError("no network")

    async def no_creds() -> None:
        return None

    monkeypatch.setattr(c, "_warm_once", boom)
    monkeypatch.setattr(c, "warm_credentials", no_creds)
    with caplog.at_level(logging.WARNING, logger="app.lm"):
        assert await c.warm_up() is False
    assert any("warm-up failed (ignored)" in r.message for r in caplog.records)
    get_settings.cache_clear()


def test_app_startup_runs_warm_up_in_background(monkeypatch):
    from fastapi.testclient import TestClient

    import app.main as main
    from app.lm import client as c

    calls: list[int] = []

    async def fake_warm_up() -> bool:
        calls.append(1)
        return True

    monkeypatch.setattr(c, "warm_up", fake_warm_up)
    with TestClient(main.app) as tc:
        assert tc.get("/health").status_code == 200
    assert calls == [1]
