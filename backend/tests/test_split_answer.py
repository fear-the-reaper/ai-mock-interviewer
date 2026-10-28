"""AMI-27: decisions commit when their line starts being spoken; a split answer is re-judged
whole (tests/e2e/BUGS.md #4)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from app.brain import Brain
from app.call import (
    ClientEnd,
    InputTranscript,
    PlaybackDone,
    SpeechStarted,
    ToolCall,
    TurnComplete,
)
from app.config import get_settings
from app.lm.grade import AnswerTiming, TranscriptChunk
from app.models import AnalysisOutput, CheckOutput, FlowOutput, load_bank, load_rubric
from tests import test_interview_loop as tl
from tests.fakes import lm as fake

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
PCM_1S = b"\x00\x01" * 16000
TX = "I would use a token bucket per API key and share the counters in Redis."
PART1 = "I'm a backend developer with four years of experience."
PART2 = " Lately I led the retry and idempotency layer."


@pytest.fixture(autouse=True)
def _reset():
    fake.reset()
    yield
    fake.reset()


def check(action: str = "move_on", relevant: bool = True, say: str = "") -> CheckOutput:
    return CheckOutput(reason="r", relevant=relevant, action=action, say=say)


def timing(*texts: str) -> AnswerTiming:
    return AnswerTiming(
        question_asked_at=0.0,
        chunks=[TranscriptChunk(text=t, at=float(i)) for i, t in enumerate(texts, 1)],
    )


def new_brain() -> Brain:
    return Brain(load_bank(SAMPLES / "bank.json"), load_rubric(SAMPLES / "rubric.json"))


@pytest.fixture
def brain() -> Brain:
    b = new_brain()
    b.defer_commit = True
    return b


@pytest.fixture
def spec_brain(monkeypatch) -> Brain:
    monkeypatch.setenv("SPECULATIVE_FLOW", "1")
    monkeypatch.setenv("FLOW_MODE", "speculative")  # AMI-25 mode; fresh is the default
    get_settings.cache_clear()
    b = new_brain()
    b.defer_commit = True
    return b


def check_texts() -> list[str]:
    return [c["parts"][0] for c in fake.calls if c["schema"] == "CheckOutput"]


# ---- Brain ------------------------------------------------------------------------------


async def test_decision_changes_nothing_until_committed(brain: Brain) -> None:
    await brain.next_line(b"")  # the greeting applies at once
    fake.push(check("follow_up", say="Which algorithm?"))
    fake.push(FlowOutput(say="unused"))
    line = await brain.next_line(PCM_1S, transcript_words=14, timing=timing(TX))
    q = brain.questions[0]
    assert line.say == "Which algorithm?" and brain.has_pending_decision
    assert q.followups == [] and q.kept_clips == [] and q.check_ms == []
    brain.commit_pending()
    assert not brain.has_pending_decision
    assert q.followups == ["Which algorithm?"] and len(q.kept_clips) == 1 and len(q.check_ms) == 1


async def test_move_on_pending_then_rejudged_as_follow_up(spec_brain: Brain) -> None:
    fake.push(FlowOutput(say="Precomputed transition to Q2."))  # Q1's speculative Flow
    await spec_brain.next_line(b"")
    await asyncio.sleep(0)
    q = spec_brain.questions[0]
    spec = q.spec_flow
    total = len(spec_brain.bank.questions)

    fake.push(check("move_on"))
    line = await spec_brain.next_line(PCM_1S, transcript_words=9, timing=timing(PART1))
    assert line.say == "Precomputed transition to Q2."
    assert spec_brain.progress == (1, total)  # Q2 not opened
    assert q.task is None and q.result is None  # no grading started
    assert q.spec_flow is spec  # kept for a re-judge

    spec_brain.discard_pending("new words")
    fake.push(check("follow_up", say="How would you share the counters?"))
    line = await spec_brain.next_line(PCM_1S * 2, transcript_words=17, timing=timing(PART1, PART2))
    assert line.say == "How would you share the counters?"
    spec_brain.commit_pending()
    assert q.followups == ["How would you share the counters?"]
    assert q.task is None and spec_brain.progress == (1, total)


async def test_rejudge_sees_the_whole_answer_and_keeps_one_clip(brain: Brain) -> None:
    await brain.next_line(b"")
    fake.push(check("follow_up", say="What are you proud of?"))
    fake.push(FlowOutput(say="x"))
    await brain.next_line(PCM_1S, transcript_words=9, timing=timing(PART1))
    brain.discard_pending("new words")
    fake.push(check("move_on"))
    fake.push(FlowOutput(say="Next question."))
    whole = PCM_1S * 3
    line = await brain.next_line(whole, transcript_words=17, timing=timing(PART1, PART2))
    assert line.say == "Next question."
    last = check_texts()[-1]
    assert "backend developer" in last and "retry and idempotency layer" in last
    brain.commit_pending()
    q = brain.questions[0]
    assert q.followups == []  # the discarded follow-up never used the budget
    assert q.task is not None  # grading started with the one whole-answer clip
    await asyncio.gather(q.task)
    grade_call = [c for c in fake.calls if c["schema"] == "GradeOutput"][0]
    audio = [p for p in grade_call["parts"] if hasattr(p, "pcm16")]
    assert [a.pcm16 for a in audio] == [whole]
    assert brain.progress[0] == 2


async def test_follow_up_budget_used_once_across_a_rejudge(brain: Brain) -> None:
    await brain.next_line(b"")
    for say in ("Which algorithm?", "Which store?"):  # first part, then the whole answer
        fake.push(check("follow_up", say=say))
        fake.push(FlowOutput(say="x"))
    await brain.next_line(PCM_1S, transcript_words=9, timing=timing(PART1))
    brain.discard_pending("new words")
    await brain.next_line(PCM_1S, transcript_words=17, timing=timing(PART1, PART2))
    brain.commit_pending()
    assert brain.questions[0].followups == ["Which store?"]
    fake.push(check("follow_up", say="And the TTL?"))  # budget spent → move_on
    fake.push(FlowOutput(say="Next question."))
    line = await brain.next_line(PCM_1S, transcript_words=5, timing=timing("Redis."))
    assert line.say == "Next question."


async def test_no_words_is_not_a_decision(brain: Brain) -> None:
    await brain.next_line(b"")
    line = await brain.next_line(PCM_1S, transcript_words=0, timing=timing())
    assert line.say == "" and not brain.has_pending_decision


async def test_finish_discards_an_unspoken_decision(brain: Brain) -> None:
    await brain.next_line(b"")
    fake.push(check("move_on"))
    fake.push(FlowOutput(say="next"))
    await brain.next_line(PCM_1S, transcript_words=14, timing=timing(TX))
    assert brain.has_pending_decision
    fake.push(AnalysisOutput(summary="done"))
    report = await brain.finish("i1")
    assert not brain.has_pending_decision
    # Nothing from the unspoken decision was kept: the open question closes as no_answer.
    assert [r.status for r in report.questions] == ["no_answer"]
    assert brain.timings.summary()["discarded_decisions"] == 1


async def test_abandon_discards_an_unspoken_decision(brain: Brain) -> None:
    await brain.next_line(b"")
    fake.push(check("move_on"))
    fake.push(FlowOutput(say="next"))
    await brain.next_line(PCM_1S, transcript_words=14, timing=timing(TX))
    await brain.abandon("ABORTED")
    q = brain.questions[0]
    assert not brain.has_pending_decision and q.task is None and q.result is None


async def test_cli_mode_applies_decisions_at_once() -> None:
    b = new_brain()  # defer_commit stays False, as in the CLI
    await b.next_line(b"")
    fake.push(check("follow_up", say="Which algorithm?"))
    fake.push(FlowOutput(say="x"))
    await b.next_line(PCM_1S, transcript_words=14, timing=timing(TX))
    assert not b.has_pending_decision and b.questions[0].followups == ["Which algorithm?"]


# ---- InterviewLoop with the real Brain ----------------------------------------------------


async def settle() -> None:
    await tl.settle(80)


async def start_loop() -> tuple[tl.H, Brain]:
    b = new_brain()
    h = await tl.H(b).started()  # type: ignore[arg-type]
    assert b.defer_commit is True  # the loop turns deferral on
    await h.push(ToolCall("g"))  # greeting
    await h.push(SpeechStarted(turn=1), TurnComplete(spoke=True, turn=1, spoke_s=3.0))
    await h.push(PlaybackDone())
    return h, b


async def stop(h: tl.H) -> None:
    await h.push(ClientEnd())
    await h.result()


async def answer(h: tl.H, text: str, seconds: int = 1) -> None:
    h.call.answer_buffer.extend(PCM_1S * seconds)
    await h.push(InputTranscript(text=text, at=1.0))


async def test_loop_rejudges_a_split_answer_and_commits_on_speech() -> None:
    h, b = await start_loop()
    total = len(b.bank.questions)
    fake.push(check("follow_up", say="What are you proud of?"))
    fake.push(FlowOutput(say="unused"))
    await answer(h, PART1)
    await h.push(ToolCall("a1"))
    await settle()
    assert h.bridge.tool_responses[-1] == ("a1", "What are you proud of?", False)
    assert b.has_pending_decision and b.questions[0].followups == []

    # The rest of the answer arrives before the line is spoken: judge the whole answer.
    fake.push(check("move_on"))
    fake.push(FlowOutput(say="Thanks. How would you make a payment endpoint safe to retry?"))
    await answer(h, PART2, seconds=2)
    await h.push(ToolCall("a2"))
    await settle()
    assert h.bridge.tool_responses[-1][1].startswith("Thanks. How would you make")
    last = check_texts()[-1]
    assert "backend developer" in last and "retry and idempotency layer" in last
    assert b.progress == (1, total)  # nothing applied yet
    assert h.loop.timings.rejudges == 1

    await h.push(SpeechStarted(turn=3))  # Live starts speaking the new line
    await settle()
    q = b.questions[0]
    assert b.progress == (2, total) and q.followups == [] and q.task is not None
    assert {"event": "progress", "position": 2, "total": total} in h.events()
    summary = h.loop.timings.summary()
    assert summary["rejudges"] == 1 and summary["discarded_decisions"] == 1
    await stop(h)


async def test_loop_duplicate_without_new_words_is_not_rejudged() -> None:
    h, b = await start_loop()
    fake.push(check("follow_up", say="Which algorithm?"))
    fake.push(FlowOutput(say="unused"))
    await answer(h, TX)
    await h.push(ToolCall("a1"))
    await settle()
    n_checks = len(check_texts())
    await h.push(ToolCall("a2", state="thinking"))  # no new words: duplicate rule, no Brain call
    await settle()
    assert len(check_texts()) == n_checks and h.loop.timings.rejudges == 0
    assert b.has_pending_decision
    await stop(h)


async def test_loop_commits_on_turn_complete_without_speech_started() -> None:
    h, b = await start_loop()
    fake.push(check("follow_up", say="Which algorithm?"))
    fake.push(FlowOutput(say="unused"))
    await answer(h, TX)
    await h.push(ToolCall("a1"))
    await settle()
    assert b.has_pending_decision
    await h.push(TurnComplete(output_transcript="Which algorithm?", spoke=True, turn=3))
    await settle()
    assert not b.has_pending_decision and b.questions[0].followups == ["Which algorithm?"]
    assert h.call.answer_buffer == bytearray()
    await stop(h)


async def test_words_after_a_spoken_decision_start_the_next_answer() -> None:
    h, b = await start_loop()
    fake.push(check("follow_up", say="Which algorithm?"))
    fake.push(FlowOutput(say="unused"))
    await answer(h, TX)
    await h.push(ToolCall("a1"))
    await settle()
    await h.push(InputTranscript(text="Token bucket.", at=2.0))  # heard after the decision
    await h.push(SpeechStarted(turn=3))
    await settle()
    loop: Any = h.loop
    assert [c.text for c in loop._chunks] == ["Token bucket."] and loop._words == 2
    await stop(h)
