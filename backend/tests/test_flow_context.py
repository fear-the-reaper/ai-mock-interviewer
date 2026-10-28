"""AMI-28: Flow rewords the next question with the conversation's context.

Owner report (interview dev-3d30ae8e): every transition was "Thanks. <bank question>". Flow ran
speculatively before the answer existed, earlier answers waited for grading, and the asked-text
record contained the greeting and a bare "Thanks.".
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any

import pytest

from app import brain as brain_mod
from app.brain import RAW_LEAD_IN, Brain, is_bare_ack, strip_greeting
from app.config import get_settings
from app.lm.client import LMTiming
from app.lm.grade import AnswerTiming, TranscriptChunk
from app.lm.prompts import flow as flow_prompt
from app.models import CheckOutput, FlowOutput, load_bank, load_rubric
from tests.fakes import lm as fake

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
PCM_1S = b"\x00\x01" * 16000
A1 = "I led our migration from on-premises servers to a multi-tenant cloud platform."
A1B = "The hardest part was moving tenant data without downtime."
A2 = "The challenge was a schema change that locked a large table during the migration."


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    # AMI-28 behaviour of flow-v3; flow-v4 (AMI-30) is covered in tests/test_stages.py.
    monkeypatch.setenv("FLOW_PROMPT", "v3")
    get_settings.cache_clear()
    fake.reset()
    yield
    fake.reset()
    get_settings.cache_clear()


def check(action: str = "move_on", relevant: bool = True, say: str = "") -> CheckOutput:
    return CheckOutput(reason="r", relevant=relevant, action=action, say=say)


def timing(*texts: str) -> AnswerTiming:
    return AnswerTiming(
        question_asked_at=0.0,
        chunks=[TranscriptChunk(text=t, at=float(i)) for i, t in enumerate(texts, 1)],
    )


def new_brain() -> Brain:
    return Brain(load_bank(SAMPLES / "bank.json"), load_rubric(SAMPLES / "rubric.json"))


def flow_prompts() -> list[str]:
    return [c["parts"][0] for c in fake.calls if c["schema"] == "FlowOutput"]


@pytest.fixture
def blocked_grading(monkeypatch):
    """Grading never finishes during the test, so context must come from Live's transcripts."""
    gate = asyncio.Event()

    async def slow_grade(*_a: Any, **_k: Any) -> Any:
        await gate.wait()
        raise AssertionError("unreachable")

    monkeypatch.setattr(brain_mod, "run_grade_timed", slow_grade)
    yield gate


# ---- context ---------------------------------------------------------------------------


async def test_fresh_flow_gets_latest_and_earlier_answers_before_grading(blocked_grading):
    b = new_brain()
    await b.next_line(b"")
    fake.push(check("move_on"))
    fake.push(FlowOutput(say="Thanks. You mentioned the migration: how did you make retries safe?"))
    line = await b.next_line(PCM_1S, transcript_words=14, timing=timing(A1))
    assert "migration" in line.say
    assert A1 in flow_prompts()[0]  # Flow saw the answer just given, not "(not yet available)"
    assert flow_prompt.NOT_YET not in flow_prompts()[0]

    fake.push(check("move_on"))
    fake.push(FlowOutput(say="next"))
    await b.next_line(PCM_1S, transcript_words=16, timing=timing(A2))
    last = flow_prompts()[-1]
    assert f"Q1: {A1}" in last  # earlier answer from Live's transcript, grading still running
    assert A2 in last
    assert flow_prompt.EARLIER_LABEL_V3 in last
    assert b.questions[0].result is None  # confirms grading had not finished
    for q in b.questions:
        if q.task:
            q.task.cancel()


async def test_follow_up_answer_is_part_of_the_question_context(blocked_grading):
    b = new_brain()
    await b.next_line(b"")
    fake.push(check("follow_up", say="What made it hard?"))
    await b.next_line(PCM_1S, transcript_words=14, timing=timing(A1))
    fake.push(check("move_on"))
    fake.push(FlowOutput(say="next"))
    await b.next_line(PCM_1S, transcript_words=10, timing=timing(A1B))
    last = flow_prompts()[-1]
    assert f"Q1: {A1}" in last and A1B in last  # main answer as context, follow-up as latest
    assert b.questions[0].answer_texts == [A1, A1B]
    for q in b.questions:
        if q.task:
            q.task.cancel()


async def test_irrelevant_answer_is_not_context():
    b = new_brain()
    await b.next_line(b"")
    fake.push(check("move_on", relevant=False))
    await b.next_line(PCM_1S, transcript_words=4, timing=timing("Can we skip this one?"))
    assert b.questions[0].answer_texts == []


async def test_graded_transcript_replaces_live_transcript():
    b = new_brain()
    await b.next_line(b"")
    fake.push(check("move_on"))
    await b.next_line(PCM_1S, transcript_words=14, timing=timing(A1))
    await asyncio.gather(*(q.task for q in b.questions if q.task))
    assert b._earlier_transcripts()[0] == (1, "fake transcript")  # the grader's, once it exists


# ---- fallbacks and waiting -------------------------------------------------------------


def _flow_stub(spec_line: str | None, fresh_delay: float):
    async def stub(*_a: Any, speculative: bool = False, **_k: Any):
        if speculative:
            if spec_line is None:
                raise RuntimeError("speculative flow failed")
            return FlowOutput(say=spec_line), LMTiming(5, 1), "speculative"
        await asyncio.sleep(fresh_delay)
        return FlowOutput(say="fresh line"), LMTiming(int(fresh_delay * 1000), 1), "text"

    return stub


async def test_fresh_mode_starts_no_speculative_flow(monkeypatch):
    """Manager task D (2026-10-23): in FLOW_MODE=fresh the speculative Flow doubled the Flow
    requests (and the 429s); it is gone, so the deadline fallback is the raw bank question."""
    monkeypatch.setenv("SPECULATIVE_FLOW", "1")
    monkeypatch.setenv("DECISION_DEADLINE_S", "0.2")
    get_settings.cache_clear()
    calls: list[bool] = []
    stub = _flow_stub("Spec line.", fresh_delay=5)

    async def counting(*a: Any, **k: Any) -> Any:
        calls.append(bool(k.get("speculative")))
        return await stub(*a, **k)

    monkeypatch.setattr(brain_mod, "run_flow_input", counting)
    b = new_brain()
    await b.next_line(b"")
    await asyncio.sleep(0.01)
    assert calls == []  # no speculative call when the question opened
    fake.push(check("move_on"))
    line = await b.next_line(PCM_1S, transcript_words=14, timing=timing(A1))
    assert line.say == f"{RAW_LEAD_IN}{b.bank.questions[1].text}"
    d = b.timings.decisions[-1]
    assert calls == [False] and d.flow_input == "raw-fallback" and d.deadline_hit


async def test_raw_question_when_fresh_and_speculative_both_miss(monkeypatch):
    monkeypatch.setenv("SPECULATIVE_FLOW", "1")
    monkeypatch.setenv("DECISION_DEADLINE_S", "0.2")
    get_settings.cache_clear()
    monkeypatch.setattr(brain_mod, "run_flow_input", _flow_stub(None, fresh_delay=5))
    b = new_brain()
    await b.next_line(b"")
    await asyncio.sleep(0.01)
    fake.push(check("move_on"))
    line = await b.next_line(PCM_1S, transcript_words=14, timing=timing(A1))
    assert line.say == f"{RAW_LEAD_IN}{b.bank.questions[1].text}"
    assert b.timings.decisions[-1].flow_input == "raw-fallback"


async def test_fresh_line_preferred_over_speculative(monkeypatch):
    monkeypatch.setenv("SPECULATIVE_FLOW", "1")
    get_settings.cache_clear()
    monkeypatch.setattr(brain_mod, "run_flow_input", _flow_stub("Spec line.", fresh_delay=0.01))
    b = new_brain()
    await b.next_line(b"")
    await asyncio.sleep(0.01)
    fake.push(check("move_on"))
    line = await b.next_line(PCM_1S, transcript_words=14, timing=timing(A1))
    assert line.say == "fresh line"
    assert b.timings.decisions[-1].flow_input == "text"


async def test_follow_up_does_not_wait_for_flow(monkeypatch):
    monkeypatch.setattr(brain_mod, "run_flow_input", _flow_stub(None, fresh_delay=5))
    b = new_brain()
    await b.next_line(b"")
    fake.push(check("follow_up", say="Which part was hardest?"))
    t0 = time.perf_counter()
    line = await asyncio.wait_for(
        b.next_line(PCM_1S, transcript_words=14, timing=timing(A1)), timeout=1
    )
    assert line.say == "Which part was hardest?"
    assert time.perf_counter() - t0 < 1
    assert not b.timings.decisions[-1].deadline_hit


async def test_rejudge_runs_fresh_flow_on_the_whole_answer():
    b = new_brain()
    b.defer_commit = True
    await b.next_line(b"")
    fake.push(check("move_on"))
    fake.push(FlowOutput(say="first"))
    await b.next_line(PCM_1S, transcript_words=12, timing=timing(A1))
    b.discard_pending("new words")
    fake.push(check("move_on"))
    fake.push(FlowOutput(say="second"))
    line = await b.next_line(PCM_1S * 2, transcript_words=22, timing=timing(A1, A1B))
    assert line.say == "second"
    prompts = flow_prompts()
    assert len(prompts) == 2 and A1B in prompts[1] and A1B not in prompts[0]


# ---- asked text ----------------------------------------------------------------------


def test_bare_ack_and_greeting_helpers():
    assert is_bare_ack("Thanks.") and is_bare_ack("Okay, great.")
    assert not is_bare_ack("Why?") and not is_bare_ack("Could you tell me about a challenge")
    greeting_turn = (
        "Hi, thanks for joining. This is a short mock interview. Let's begin. "
        "To start, tell me about yourself and what you do."
    )
    assert strip_greeting(greeting_turn, "To start, tell me about yourself and what you do.") == (
        "To start, tell me about yourself and what you do."
    )
    assert strip_greeting("Something unrelated entirely.", "Tell me about yourself.") == (
        "Tell me about yourself."
    )


async def test_ack_turn_does_not_consume_the_pending_question():
    b = new_brain()
    await b.next_line(b"")
    b.record_asked_text(f"{b.bank.greeting} {b.bank.questions[0].text}")
    assert b.questions[0].asked_text == b.bank.questions[0].text  # greeting dropped
    fake.push(check("move_on"))
    fake.push(FlowOutput(say="Thanks. Could you tell me how you would make retries safe?"))
    await b.next_line(PCM_1S, transcript_words=14, timing=timing(A1))
    planned = b.questions[1].asked_text
    b.record_asked_text("Thanks.")
    assert b.questions[1].asked_text == planned  # still waiting for the real line
    b.record_asked_text("Could you tell me how you would make retries safe?")
    assert b.questions[1].asked_text == "Could you tell me how you would make retries safe?"
    assert "Thanks." not in b._asked_so_far()


# ---- prompt ---------------------------------------------------------------------------


def test_v3_prompt_rules():
    v3 = flow_prompt.system_text("v3")
    assert "open with a short clause that names it" in v3
    assert "Never link through a lesson, opinion or" in v3
    assert "keep every part of the next question" in v3
    assert "Never use the candidate's name." in v3
    assert "Never praise, judge or summarise it." in v3  # the document's rules are kept
    assert flow_prompt.system_text("v2") == flow_prompt.SYSTEM_TEXT
    assert flow_prompt.version_text("v3") == "flow-v3-text"


async def test_flow_prompt_setting_selects_the_system_text(monkeypatch):
    from app.lm.flow import run_flow_input

    await run_flow_input("B", ["Q1"], [(1, A1)], "Q1", PCM_1S, "Q2", A2)
    assert fake.calls[-1]["system"] == flow_prompt.SYSTEM_TEXT_V3
    monkeypatch.setenv("FLOW_PROMPT", "v2")
    get_settings.cache_clear()
    await run_flow_input("B", ["Q1"], [(1, A1)], "Q1", PCM_1S, "Q2", A2)
    assert fake.calls[-1]["system"] == flow_prompt.SYSTEM_TEXT
    monkeypatch.setenv("FLOW_PROMPT", "v4")
    get_settings.cache_clear()
    await run_flow_input("B", ["Q1"], [(1, A1)], "Q1", PCM_1S, "Q2", A2)
    assert fake.calls[-1]["system"] == flow_prompt.SYSTEM_TEXT_V4
