import logging
from pathlib import Path

import pytest

from app.brain import MAX_CLARIFY, NUDGE_LINE, Brain, State
from app.config import get_settings
from app.lm.client import LMError
from app.models import (
    AnalysisOutput,
    CheckOutput,
    CriterionScore,
    FlowOutput,
    GradeOutput,
    load_bank,
    load_rubric,
)
from tests.fakes import lm as fake

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
PCM = b"\x00\x01" * 16000


def check(action="move_on", relevant=True, say=""):
    return CheckOutput(reason="r", relevant=relevant, action=action, say=say)


def grade(d=3, t=3, c=3, transcript="I would use a token bucket"):
    return GradeOutput(
        transcript=transcript,
        criteria=[
            CriterionScore(id="depth", score=d),
            CriterionScore(id="tradeoffs", score=t),
            CriterionScore(id="clarity", score=c),
        ],
    )


@pytest.fixture(autouse=True)
def _reset():
    fake.reset()
    yield
    fake.reset()


@pytest.fixture
def brain():
    return Brain(load_bank(SAMPLES / "bank.json"), load_rubric(SAMPLES / "rubric.json"))


async def started(brain: Brain) -> Brain:
    line = await brain.next_line(b"")
    assert line.say.startswith(brain.bank.greeting) and brain.bank.questions[0].text in line.say
    assert brain.state == State.SESSION and brain.progress == (1, len(brain.bank.questions))
    return brain


async def test_greeting_comes_from_next_line(brain):
    await started(brain)
    assert fake.calls == []  # no model call for the greeting


async def test_nudge_returns_fixed_line_without_model(brain):
    await started(brain)
    assert (await brain.next_line(PCM, nudge=True)).say == NUDGE_LINE
    assert fake.calls == []


async def test_no_words_returns_empty_say(brain):
    await started(brain)
    assert (await brain.next_line(PCM, transcript_words=0)).say == ""
    assert (await brain.next_line(b"")).say == ""
    assert fake.calls == []


async def test_move_on_returns_flow_say_and_advances(brain):
    await started(brain)
    fake.push(check("move_on"))
    fake.push(FlowOutput(say="Thanks. Next, idempotency?"))
    line = await brain.next_line(PCM)
    assert line.say == "Thanks. Next, idempotency?" and not line.end
    assert brain.progress == (2, 5)
    assert {c["schema"] for c in fake.calls[:2]} == {"CheckOutput", "FlowOutput"}


async def test_follow_up_keeps_question_open_and_is_used_once(brain):
    await started(brain)
    fake.push(check("follow_up", say="Which algorithm?"))
    fake.push(FlowOutput(say="discarded"))
    line = await brain.next_line(PCM)
    assert line.say == "Which algorithm?" and brain.progress == (1, 5)
    assert brain.questions[0].followups == ["Which algorithm?"]
    # a second follow_up is treated as move_on
    fake.push(check("follow_up", say="And another?"))
    fake.push(FlowOutput(say="next q"))
    assert (await brain.next_line(PCM)).say == "next q"
    assert "Follow-ups left: 0" in fake.calls[2]["parts"][0]


async def test_clarify_capped_at_two(brain):
    await started(brain)
    for _ in range(MAX_CLARIFY):
        fake.push(check("clarify", relevant=False, say="Simpler words?"))
        fake.push(FlowOutput(say="x"))
        assert (await brain.next_line(PCM)).say == "Simpler words?"
    fake.push(check("clarify", relevant=False, say="Again?"))
    fake.push(FlowOutput(say="next q"))
    assert (await brain.next_line(PCM)).say == "next q"
    assert brain.questions[0].result.status == "no_answer"  # clarification requests are not answers


async def test_empty_say_with_follow_up_is_move_on(brain):
    await started(brain)
    fake.push(check("follow_up", say="   "))
    fake.push(FlowOutput(say="next q"))
    assert (await brain.next_line(PCM)).say == "next q"


async def test_irrelevant_answer_closes_with_lowest_score(brain):
    await started(brain)
    fake.push(check("move_on", relevant=False))  # "I don't know" / skip
    fake.push(FlowOutput(say="next q"))
    await brain.next_line(PCM)
    r = brain.questions[0].result
    assert r.status == "no_answer" and r.score == 1.0
    assert all(c.score == 1 for c in r.result.criteria)


async def test_check_failure_falls_back_to_move_on_with_raw_next_text(brain):
    await started(brain)
    fake.push(LMError("check down"), schema=CheckOutput)
    fake.push(LMError("flow down"), schema=FlowOutput)
    line = await brain.next_line(PCM)
    assert line.say == "Okay. " + brain.bank.questions[1].text  # raw text with a lead-in
    assert brain.progress == (2, 5)
    assert brain.questions[0].task is not None  # answer kept and grading started
    await brain.questions[0].task


async def test_last_question_returns_closing_with_end(brain):
    await started(brain)
    n = len(brain.bank.questions)
    line = None
    for i in range(n):
        fake.push(check("move_on"))
        if i < n - 1:
            fake.push(FlowOutput(say=f"q{i + 2}"))
        fake.push(grade())
        line = await brain.next_line(PCM)
    assert line is not None and line.say == brain.bank.closing and line.end
    assert brain.state == State.ANALYZING
    # Flow skipped on the last question
    assert sum(c["schema"] == "FlowOutput" for c in fake.calls) == n - 1
    await brain.finish("x")


async def test_record_asked_text_overwrites_from_output_transcript(brain):
    await started(brain)
    # AMI-28: question 1 keeps Live's wording of the question but drops the greeting before it.
    brain.record_asked_text("Hi there. So how would you design a rate limiter for a public API?")
    spoken_q = "So how would you design a rate limiter for a public API?"
    assert brain.questions[0].asked_text == spoken_q
    fake.push(check("follow_up", say="Planned follow-up?"))
    fake.push(FlowOutput(say="x"))
    await brain.next_line(PCM)
    brain.record_asked_text("Spoken follow-up?")
    assert brain.questions[0].followups == ["Spoken follow-up?"]


async def test_finish_awaits_grading_computes_scores_and_calls_hook(brain):
    await started(brain)
    graded = []
    brain.on_question_graded = lambda r: _append(graded, r)
    fake.push(check("move_on"))
    fake.push(FlowOutput(say="q2"))
    fake.push(grade(5, 3, 3))
    await brain.next_line(PCM)  # q1 closes and grades; q2 opens
    fake.push(AnalysisOutput(summary="done"))
    report = await brain.finish("int-1")  # q2 still open: closed as no_answer
    assert brain.state == State.ABORTED  # ended early by the caller
    assert [r.status for r in report.questions] == ["graded", "no_answer"]
    assert report.questions[0].score == 4.0
    assert report.criteria == {"depth": 3.0, "tradeoffs": 2.0, "clarity": 2.0}
    assert report.overall_score == 2.5
    assert report.analysis.summary == "done"
    assert [r.position for r in graded] == [1]
    assert brain.questions[0].kept_clips == []  # audio dropped after grading
    steps = [s for s, _, _ in brain.timing_rows()]
    assert steps == ["check", "flow", "grade", "analyze"]


async def test_finish_marks_ungraded_and_excludes_from_averages(brain):
    await started(brain)
    fake.push(check("move_on"))
    fake.push(FlowOutput(say="q2"))
    fake.push(LMError("grader down"), schema=GradeOutput)
    await brain.next_line(PCM)
    fake.push(check("move_on"))
    fake.push(FlowOutput(say="q3"))
    fake.push(grade(4, 4, 4))
    await brain.next_line(PCM)
    fake.push(AnalysisOutput(summary="s"))
    report = await brain.finish("int-2")  # q3 open: closed as no_answer (all 1s)
    assert [r.status for r in report.questions] == ["ungraded", "graded", "no_answer"]
    assert report.questions[0].score is None
    # (4 + 1) / 2, ungraded excluded
    assert report.criteria == {"depth": 2.5, "tradeoffs": 2.5, "clarity": 2.5}
    assert report.overall_score == 2.5


async def test_abandon_saves_landed_grades_runs_no_analysis(brain):
    await started(brain)
    graded = []

    async def hook(r):
        graded.append(r)

    brain.on_question_graded = hook
    fake.push(check("move_on"))
    fake.push(FlowOutput(say="next q"))
    fake.push(grade(4, 3, 3))  # grading result for Q1
    await brain.next_line(PCM)  # closes Q1 → background grading task
    await brain.abandon("ABORTED")
    assert brain.state == State.ABORTED
    assert [r.position for r in graded] == [1]
    assert not any(c["schema"] == "AnalysisOutput" for c in fake.calls)


async def test_finish_survives_analysis_failure(brain):
    await started(brain)
    fake.push(LMError("analysis down"), schema=AnalysisOutput)
    report = await brain.finish("int-3")
    assert "unavailable" in report.analysis.summary
    assert report.questions[0].status == "no_answer"  # open question closed with nothing


async def test_brain_logs_transitions_and_decisions(brain, caplog):
    caplog.set_level(logging.INFO, logger="app.brain")
    await started(brain)
    fake.push(check("follow_up", say="Which algorithm?"))
    fake.push(FlowOutput(say="x"))
    await brain.next_line(PCM)
    msgs = [r.getMessage() for r in caplog.records]
    assert any(m.startswith("state GREETING→SESSION") for m in msgs)
    assert any("action=follow_up" in m and "check=" in m and "flow=" in m for m in msgs)


async def _append(lst, r):
    lst.append(r)


async def test_flow_past_decision_deadline_uses_raw_question(brain, monkeypatch):
    """dev-51eaf42a turn 17: Flow timed out (30 s) then retried; the candidate waited 35 s.
    Once Check has answered and the deadline passes, the raw question is used."""
    import asyncio as _asyncio

    import app.brain as brain_mod

    monkeypatch.setenv("DECISION_DEADLINE_S", "0.05")
    get_settings.cache_clear()

    async def slow_flow(*a, **k):
        await _asyncio.sleep(5)
        raise AssertionError("flow should have been cancelled")

    monkeypatch.setattr(brain_mod, "run_flow_input", slow_flow)
    await started(brain)
    fake.push(check("move_on"))
    t0 = _asyncio.get_event_loop().time()
    line = await brain.next_line(PCM)
    assert _asyncio.get_event_loop().time() - t0 < 1.0
    assert line.say == "Okay. " + brain.bank.questions[1].text
    d = brain.timings.decisions[-1]
    assert d.flow_timed_out and d.deadline_hit and d.flow_ms is None and d.check_ms is not None
    assert brain.timings.summary()["flow_deadline_hits"] == 1


async def test_check_past_decision_deadline_is_awaited(brain, monkeypatch):
    import asyncio as _asyncio

    import app.brain as brain_mod

    monkeypatch.setenv("DECISION_DEADLINE_S", "0.05")
    get_settings.cache_clear()
    real_check = brain_mod.run_check_input

    async def slow_check(*a, **k):
        await _asyncio.sleep(0.2)
        return await real_check(*a, **k)

    monkeypatch.setattr(brain_mod, "run_check_input", slow_check)
    await started(brain)
    fake.push(check("follow_up", say="Why?"))
    fake.push(FlowOutput(say="next"))
    line = await brain.next_line(PCM)
    assert line.say == "Why?"  # Check's decision was waited for, not replaced
    assert brain.timings.decisions[-1].deadline_hit


def test_timings_rows_and_summary_shape(brain):
    from app.timings import Decision

    brain.timings.decisions.append(Decision("q1", "move_on", 5000, 4000, 5000, 12.0, 20))
    brain.timings.decisions.append(
        Decision("q2", "follow_up", 7000, 7000, 6000, 8.0, 10, flow_timed_out=True)
    )
    brain.timings.grades.append(("q1", 9000))
    brain.timings.analysis_ms = 13000
    s = brain.timings.summary()
    assert s["decisions"] == 2 and s["brain_wait_ms"]["avg"] == 6000
    assert s["brain_wait_ms"]["max"] == 7000 and s["check_ms"]["n"] == 2
    assert s["grade_ms"]["avg"] == 9000 and s["analysis_ms"] == 13000
    assert s["flow_deadline_hits"] == 1 and s["audio_s_per_decision"] == 10.0
    assert brain.timings.rows() == [
        ("check", "q1", 4000),
        ("flow", "q1", 5000),
        ("check", "q2", 7000),
        ("flow", "q2", 6000),
        ("grade", "q1", 9000),
        ("analyze", "-", 13000),
    ]
    assert "brain wait" in brain.timings.format_block()
