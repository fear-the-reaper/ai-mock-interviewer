"""BUGS.md #6: Live's input transcription returned the interviewer's own line as the answer.
BUGS.md #14: a whole-transcript echo is not an answer (no Check, Flow or intro check)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import pytest

from app.brain import Brain, NextLine, State, detect_echo
from app.config import get_settings
from app.lm.client import AudioPart
from app.lm.grade import AnswerTiming, TranscriptChunk
from app.models import CheckOutput, FlowOutput, IntroBlock, load_bank, load_rubric
from tests.fakes import lm as fake

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
PCM = b"\x00\x01" * 16000
LINE = "Looking back at that migration, what is one thing you would do differently now?"


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    monkeypatch.setenv("FLOW_PROMPT", "v4")
    monkeypatch.setenv("CHECK_PROMPT", "v3")
    get_settings.cache_clear()
    fake.reset()
    yield
    fake.reset()
    get_settings.cache_clear()


def timing(text: str) -> AnswerTiming:
    return AnswerTiming(question_asked_at=0.0, chunks=[TranscriptChunk(text=text, at=1.0)])


# ---- the detector -------------------------------------------------------------------------


def test_exact_echo_is_full() -> None:
    assert detect_echo(LINE, LINE) == (None, "full")
    assert detect_echo(LINE.lower().replace(",", "").replace("?", ""), LINE) == (None, "full")
    assert detect_echo("Looking back at that migration, what is one thing you would do", LINE) == (
        None,
        "full",
    )


def test_prefix_echo_is_stripped() -> None:
    t = LINE + " His main concern was that a gradual migration would cost more."
    assert detect_echo(t, LINE) == (
        "His main concern was that a gradual migration would cost more.",
        "prefix",
    )


def test_genuine_answer_sharing_words_is_kept() -> None:
    for t in (
        "Looking back, I would have automated the replication checks from the start.",
        "I would do things differently now.",
        "The migration taught me to test the rollback first.",
    ):
        assert detect_echo(t, LINE) == (t, None)
    assert detect_echo("", LINE) == ("", None) and detect_echo("hi", None) == ("hi", None)


# ---- in the Brain --------------------------------------------------------------------------


async def _brain_at_followup() -> Brain:
    """Backend bank, question 1 answered, the follow-up LINE committed (spoken)."""
    b = Brain(load_bank(SAMPLES / "bank.json"), load_rubric(SAMPLES / "rubric.json"))
    await b.next_line(b"")
    fake.push(CheckOutput(reason="r", relevant=True, action="follow_up", say=LINE, note="n1"))
    await b.next_line(PCM, transcript_words=8, timing=timing("A token bucket per key in Redis."))
    fake.reset()
    return b


def _check_call() -> dict[str, Any]:
    return [c for c in fake.calls if c["schema"] == "CheckOutput"][-1]


async def test_full_echo_is_not_an_answer(caplog: Any) -> None:
    """BUGS.md #14 (replaces #6's Check and Flow on the audio, which judged session 3d1ffa84's
    echo as an off-topic answer and moved on): no verdict, the question stays open."""
    b = await _brain_at_followup()
    q = b.questions[-1]
    decisions = len(b.timings.decisions)
    with caplog.at_level(logging.WARNING):
        line = await b.next_line(PCM, transcript_words=14, timing=timing(LINE))
    assert line == NextLine("", kind="echo")
    assert any("not an answer" in r.message for r in caplog.records)
    assert fake.calls == []  # no Check, no Flow
    assert b.questions[-1] is q and q.result is None and q.followups == [LINE]
    assert b.state == State.SESSION and not b.has_pending_decision
    assert len(b.timings.decisions) == decisions
    assert b.timings.echo_transcripts == 1 and b.timings.echo_only_turns == 1
    assert b.timings.summary()["echo_only_turns"] == 1
    # The candidate's real answer that follows is judged as usual, on its transcript.
    fake.push(CheckOutput(reason="r", relevant=True, action="move_on", say="", note="n2"))
    answer = "I would test the rollback before the cutover."
    await b.next_line(PCM, transcript_words=8, timing=timing(answer))
    check = _check_call()
    assert answer in check["parts"][0]
    assert not any(isinstance(p, AudioPart) for p in check["parts"])


async def test_prefix_echo_sends_only_the_answer_as_text() -> None:
    b = await _brain_at_followup()
    fake.push(CheckOutput(reason="r", relevant=True, action="move_on", say="", note="n2"))
    answer = "I would test the rollback before the cutover."
    await b.next_line(PCM, transcript_words=24, timing=timing(f"{LINE} {answer}"))
    text = _check_call()["parts"][0]
    assert f'Candidate\'s answer (transcript): "{answer}"' in text
    assert b.timings.echo_transcripts == 1 and b.timings.decisions[-1].check_input == "text"


async def test_genuine_answer_is_unchanged() -> None:
    b = await _brain_at_followup()
    fake.push(CheckOutput(reason="r", relevant=True, action="move_on", say="", note="n2"))
    answer = "Looking back, I would have automated the replication checks from the start."
    await b.next_line(PCM, transcript_words=12, timing=timing(answer))
    assert answer in _check_call()["parts"][0] and b.timings.echo_transcripts == 0


async def test_intro_echo_is_not_an_answer() -> None:
    """BUGS.md #14: the intro stays open (it used to move on to question 1 unchecked)."""
    bank = load_bank(SAMPLES / "bank.json")
    bank = bank.model_copy(
        update={"intro": IntroBlock(opening="Hi{name_clause}.", question="Tell me about you.")}
    )
    b = Brain(bank, load_rubric(SAMPLES / "rubric.json"))
    greeting = await b.next_line(b"")
    line = await b.next_line(PCM, transcript_words=5, timing=timing(greeting.say))
    assert line == NextLine("", kind="echo") and fake.calls == []
    assert b.state == State.INTRO and b.timings.echo_only_turns == 1
    fake.push(FlowOutput(say="How would you design a rate limiter?"))
    line = await b.next_line(PCM, transcript_words=4, timing=timing("I build backend services."))
    assert [c["schema"] for c in fake.calls][0] == "IntroCheckOutput"
    assert line.kind == "question" and b.state == State.SESSION
