from pathlib import Path

import pytest

from app.lm.analyze import run_analyze
from app.lm.check import run_check, run_check_timed
from app.lm.client import AudioPart, LMError, LMTiming
from app.lm.flow import run_flow
from app.lm.grade import AnswerTiming, TranscriptChunk, count_fillers, metrics, run_grade
from app.models import (
    AnalysisOutput,
    CheckOutput,
    CriterionScore,
    FlowOutput,
    GradeOutput,
    QuestionResult,
    load_bank,
    load_rubric,
)
from tests.fakes import lm as fake

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
PCM = b"\x00\x01" * 16000  # 1 s


@pytest.fixture(autouse=True)
def _reset():
    fake.reset()
    yield
    fake.reset()


@pytest.fixture
def bank():
    return load_bank(SAMPLES / "bank.json")


@pytest.fixture
def rubric():
    return load_rubric(SAMPLES / "rubric.json")


async def test_check_fills_prompt_and_uses_temperature_02(bank):
    fake.push(
        CheckOutput(reason="vague", relevant=True, action="follow_up", say="Which algorithm?")
    )
    out = await run_check(bank.questions[0], "How would you design a rate limiter?", [], PCM)
    assert out.action == "follow_up"
    c = fake.calls[0]
    assert c["temperature"] == 0.2
    assert "Follow-ups left: 1" in c["parts"][0]
    assert isinstance(c["parts"][1], AudioPart) and c["parts"][1].pcm16 == PCM


async def test_check_timed_returns_timing(bank):
    out, t = await run_check_timed(bank.questions[0], "asked", [], PCM)
    assert isinstance(out, CheckOutput) and isinstance(t, LMTiming)
    assert t.attempts == 1 and t.audio_s == 1.0


async def test_check_zero_followups_left_after_one(bank):
    await run_check(bank.questions[0], "asked", ["Which algorithm?"], PCM)
    assert "Follow-ups left: 0" in fake.calls[0]["parts"][0]
    assert (
        "Follow-ups already asked on this question: Which algorithm?" in fake.calls[0]["parts"][0]
    )


async def test_flow_puts_audio_between_text_parts():
    fake.push(FlowOutput(say="Thanks. Next, how do you keep an API idempotent?"))
    out = await run_flow(
        "Backend", ["Q1 asked"], [(1, "I said things")], "Q1 asked", PCM, "Q2 text"
    )
    assert "idempotent" in out.say
    parts = fake.calls[0]["parts"]
    assert (
        isinstance(parts[0], str) and isinstance(parts[1], AudioPart) and isinstance(parts[2], str)
    )
    assert "Q1: I said things" in parts[0]
    assert "Next question to ask (keep its meaning): Q2 text" in parts[2]
    assert fake.calls[0]["temperature"] == 0.2


async def test_grade_sends_all_clips_at_temperature_zero(bank, rubric):
    await run_grade(bank.questions[0], "asked", ["fu1"], rubric, [PCM, PCM])
    c = fake.calls[0]
    assert c["temperature"] == 0.0
    assert sum(isinstance(p, AudioPart) for p in c["parts"]) == 2
    assert "depth (Technical depth)" in c["parts"][0]
    assert "- fu1" in c["parts"][0]


async def test_grade_aligns_missing_criteria_to_score_one(bank, rubric):
    fake.push(GradeOutput(transcript="t", criteria=[CriterionScore(id="depth", score=4)]))
    out = await run_grade(bank.questions[0], "asked", [], rubric, [PCM])
    assert [c.id for c in out.criteria] == ["depth", "tradeoffs", "clarity"]
    assert [c.score for c in out.criteria] == [4, 1, 1]


async def test_grade_propagates_lm_error(bank, rubric):
    fake.push(LMError("down"))
    with pytest.raises(LMError):
        await run_grade(bank.questions[0], "asked", [], rubric, [PCM])


async def test_analyze_payload_has_scores_and_temperature_zero():
    q = QuestionResult(
        position=1, question_id="rate-limiter", asked_text="a", status="graded", score=3.5
    )
    fake.push(AnalysisOutput(summary="You did fine."))
    out = await run_analyze([q], {"depth": 3.5}, 3.5)
    assert out.summary == "You did fine."
    assert fake.calls[0]["temperature"] == 0.0
    assert '"overall_score": 3.5' in fake.calls[0]["parts"][0]
    assert '"rate-limiter"' in fake.calls[0]["parts"][0]


def test_count_fillers():
    assert count_fillers("Um, I'd use, like, a token bucket, you know.") == 3
    assert count_fillers("Token bucket.") == 0


def test_metrics_arithmetic():
    timing = AnswerTiming(
        question_asked_at=10.0,
        chunks=[
            TranscriptChunk("", 10.5),
            TranscriptChunk("I'd use", 12.0),
            TranscriptChunk("a bucket", 13.0),
        ],
        answer_seconds=30.0,
        followups_needed=1,
    )
    m = metrics("um I'd use a token bucket", timing)
    assert m.words == 6
    assert m.words_per_minute == 12.0
    assert m.time_to_first_word_s == 2.0
    assert m.fillers_per_100_words == pytest.approx(16.7, abs=0.1)
    assert m.followups_needed == 1


def test_metrics_empty_sets_do_not_divide_by_zero():
    m = metrics("", AnswerTiming(question_asked_at=0.0))
    assert m.words == 0 and m.words_per_minute == 0 and m.fillers_per_100_words == 0
    assert m.time_to_first_word_s is None
