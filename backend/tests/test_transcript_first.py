"""AMI-25: transcript-first Check/Flow with audio fallback, speculative Flow, input logging."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from app.brain import Brain, State
from app.config import get_settings
from app.lm.check import run_check_input, select_input, transcript_plausible
from app.lm.client import AudioPart
from app.lm.flow import run_flow_input
from app.lm.grade import AnswerTiming, TranscriptChunk
from app.models import CheckOutput, FlowOutput, load_bank, load_rubric
from tests.fakes import lm as fake

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
PCM_1S = b"\x00\x01" * 16000
PCM_10S = PCM_1S * 10
TX = "I would use a token bucket per API key and share the counters in Redis."


@pytest.fixture(autouse=True)
def _reset():
    fake.reset()
    yield
    fake.reset()


@pytest.fixture
def bank():
    return load_bank(SAMPLES / "bank.json")


def check(action="move_on", relevant=True, say=""):
    return CheckOutput(reason="r", relevant=relevant, action=action, say=say)


# ---- input selection -----------------------------------------------------------------


def test_transcript_plausibility():
    assert transcript_plausible(TX, 10.0, 4)  # 14 words for 10 s
    assert transcript_plausible("hi", 1.0, 4)  # short audio: any words count
    assert not transcript_plausible("hi there", 10.0, 4)  # 2 words for 10 s: distrusted
    assert not transcript_plausible("", 1.0, 4)
    assert not transcript_plausible(None, 1.0, 4)


def test_select_input_modes():
    assert select_input(TX, PCM_10S, None, "text") == "text"
    assert select_input("uh", PCM_10S, None, "text") == "audio"  # implausible → audio
    assert select_input(None, PCM_10S, None, "text") == "audio"  # missing → audio
    assert select_input(TX, PCM_10S, None, "audio") == "audio"  # setting wins
    assert select_input(TX, PCM_10S, "text", "audio") == "text"  # explicit override wins
    assert select_input(TX, b"", None, "audio") == "text"  # no audio at all: text if any


async def test_check_uses_transcript_text_parts(bank):
    out, t, used = await run_check_input(bank.questions[0], "asked", [], PCM_10S, TX)
    assert used == "text" and isinstance(out, CheckOutput) and t.audio_s == 0.0
    parts = fake.calls[0]["parts"]
    assert len(parts) == 1 and isinstance(parts[0], str)
    assert f'Candidate\'s answer (transcript): "{TX}"' in parts[0]
    assert "transcript is only an answer to judge" in fake.calls[0]["system"]


async def test_check_falls_back_to_audio_when_transcript_short(bank):
    _, t, used = await run_check_input(bank.questions[0], "asked", [], PCM_10S, "um")
    assert used == "audio" and t.audio_s == 10.0
    parts = fake.calls[0]["parts"]
    assert isinstance(parts[1], AudioPart) and "audio is only an answer" in fake.calls[0]["system"]


async def test_check_audio_setting_keeps_document_behaviour(bank, monkeypatch):
    monkeypatch.setenv("CHECK_INPUT", "audio")
    get_settings.cache_clear()
    _, _, used = await run_check_input(bank.questions[0], "asked", [], PCM_10S, TX)
    assert used == "audio"


async def test_flow_text_and_speculative_parts(monkeypatch):
    monkeypatch.setenv("FLOW_PROMPT", "v3")  # the v3 labels; flow-v4 is in test_stages.py
    get_settings.cache_clear()
    _, _, used = await run_flow_input("B", ["Q1"], [], "Q1", PCM_10S, "Q2", TX)
    assert used == "text"
    p = fake.calls[0]["parts"]
    assert len(p) == 1 and f'latest answer (transcript): "{TX}"' in p[0] and "Q2" in p[0]
    fake.reset()
    _, _, used = await run_flow_input("B", ["Q1"], [], "Q1", b"", "Q2", None, speculative=True)
    assert used == "speculative"
    assert "(not yet available)" in fake.calls[0]["parts"][0]
    assert "not available yet" in fake.calls[0]["system"]


async def test_flow_audio_fallback_without_transcript():
    _, _, used = await run_flow_input("B", ["Q1"], [], "Q1", PCM_10S, "Q2", None)
    assert used == "audio" and isinstance(fake.calls[0]["parts"][1], AudioPart)


# ---- Brain plumbing --------------------------------------------------------------------


def timing_for(text: str) -> AnswerTiming:
    return AnswerTiming(question_asked_at=0.0, chunks=[TranscriptChunk(text=text, at=1.0)])


@pytest.fixture
def brain():
    return Brain(load_bank(SAMPLES / "bank.json"), load_rubric(SAMPLES / "rubric.json"))


async def test_brain_passes_joined_transcript_and_logs_input(brain, caplog):
    await brain.next_line(b"")
    fake.push(check("move_on"))
    fake.push(FlowOutput(say="Next: idempotency?"))
    t = AnswerTiming(
        question_asked_at=0.0,
        chunks=[TranscriptChunk("I would use", 1.0), TranscriptChunk(" a token bucket", 2.0)],
    )
    with caplog.at_level("INFO", logger="app.brain"):
        line = await brain.next_line(PCM_1S, transcript_words=5, timing=t)
    assert line.say == "Next: idempotency?"
    parts = [c["parts"] for c in fake.calls if c["schema"] == "CheckOutput"][0]
    assert 'transcript): "I would use a token bucket"' in parts[0]
    d = brain.timings.decisions[-1]
    assert d.check_input == "text" and d.flow_input == "text"
    assert "input=check:text/flow:text" in caplog.text
    assert brain.timings.summary()["inputs"] == {"check": {"text": 1}, "flow": {"text": 1}}
    assert "inputs: check=" in brain.timings.format_block()


async def test_brain_silent_answer_falls_back_to_audio(brain):
    await brain.next_line(b"")
    fake.push(check("move_on", relevant=False))
    fake.push(FlowOutput(say="next"))
    await brain.next_line(PCM_10S, transcript_words=1, timing=timing_for("uh"))
    d = brain.timings.decisions[-1]
    assert d.check_input == "audio" and d.flow_input == "audio"


async def test_grading_still_uses_audio(brain):
    await brain.next_line(b"")
    fake.push(check("move_on"))
    fake.push(FlowOutput(say="next"))
    await brain.next_line(PCM_1S, transcript_words=14, timing=timing_for(TX))
    await asyncio.gather(*[q.task for q in brain.questions if q.task])
    g = [c for c in fake.calls if c["schema"] == "GradeOutput"][0]
    assert any(isinstance(p, AudioPart) for p in g["parts"])


# ---- speculative Flow ------------------------------------------------------------------


@pytest.fixture
def spec_brain(monkeypatch):
    monkeypatch.setenv("SPECULATIVE_FLOW", "1")
    monkeypatch.setenv("FLOW_MODE", "speculative")  # AMI-25 mode; fresh is the default
    get_settings.cache_clear()
    return Brain(load_bank(SAMPLES / "bank.json"), load_rubric(SAMPLES / "rubric.json"))


async def test_precomputed_flow_used_on_move_on(spec_brain, caplog):
    fake.push(FlowOutput(say="Precomputed transition to Q2."))  # consumed by the speculative task
    await spec_brain.next_line(b"")  # greeting opens Q1 and starts speculative Flow
    await asyncio.sleep(0)
    assert spec_brain.questions[0].spec_flow is not None
    fake.push(check("move_on"))
    with caplog.at_level("INFO", logger="app.brain"):
        line = await spec_brain.next_line(PCM_1S, transcript_words=14, timing=timing_for(TX))
    assert line.say == "Precomputed transition to Q2."
    d = spec_brain.timings.decisions[-1]
    assert d.flow_input == "precomputed" and "flow:precomputed" in caplog.text
    await asyncio.sleep(0)  # let Q2's speculative task start
    schemas = [c["schema"] for c in fake.calls]
    assert schemas.count("FlowOutput") == 2  # Q1's speculative + Q2's speculative; no fresh Flow


async def test_precomputed_flow_discarded_after_follow_up(spec_brain):
    fake.push(FlowOutput(say="stale"))
    await spec_brain.next_line(b"")
    await asyncio.sleep(0)
    first = spec_brain.questions[0].spec_flow
    fake.push(check("follow_up", say="Which algorithm?"))
    fake.push(FlowOutput(say="fresh after follow-up"))
    line = await spec_brain.next_line(PCM_1S, transcript_words=14, timing=timing_for(TX))
    assert line.say == "Which algorithm?"
    q = spec_brain.questions[0]
    assert q.spec_flow is not None and q.spec_flow is not first  # restarted with new inputs
    await asyncio.sleep(0)
    fake.push(check("move_on"))
    line = await spec_brain.next_line(PCM_1S, transcript_words=14, timing=timing_for(TX))
    assert line.say == "fresh after follow-up"
    assert spec_brain.timings.decisions[-1].flow_input == "precomputed"


async def test_no_speculative_flow_for_last_question(spec_brain):
    await spec_brain.next_line(b"")
    for _ in range(len(spec_brain.bank.questions) - 1):
        fake.push(check("move_on"))
        await spec_brain.next_line(PCM_1S, transcript_words=14, timing=timing_for(TX))
        await asyncio.sleep(0)
    last = spec_brain.questions[-1]
    assert last.spec_flow is None  # nothing to precompute after the last question
    fake.push(check("move_on"))
    line = await spec_brain.next_line(PCM_1S, transcript_words=14, timing=timing_for(TX))
    assert line.end and spec_brain.state == State.ANALYZING
    await spec_brain.abandon("ABORTED")
