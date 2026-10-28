"""tests/e2e/BUGS.md #15: no spoken feedback when the final analysis took longer than LM_TIMEOUT_S.

Session d50b3334 (26 Oct): the v6 analysis input carries every earlier session, the call took
17-18 s, and three attempts timed out at the shared 20 s LM_TIMEOUT_S. The analysis now has its
own timeout (ANALYSIS_TIMEOUT_S), the outer wait covers it, and a failure is retried once after
the call so the stored report is complete. Times are scaled 1:100 (20 s -> 0.2 s).
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from app import brain as brain_mod
from app.call import ClientEnd, SocketClosed, ToolCall
from app.config import get_settings
from app.lm.analyze import ANALYSIS_RETRIES, analysis_budget_s, run_analyze_timed
from app.lm.client import LMError
from app.models import AnalysisOutput, AnalysisV5Output
from tests.fakes import lm as fake
from tests.test_feedback_stage import SPOKEN, Run, _reset  # noqa: F401  (fixture)

FALLBACK_SUMMARY = "Written feedback is unavailable because of a system error."


@pytest.fixture(autouse=True)
def _scaled(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("LM_TIMEOUT_S", "0.2")  # 20 s
    monkeypatch.setenv("ANALYSIS_TIMEOUT_S", "0.6")  # 60 s
    monkeypatch.setenv("ANALYSIS_RETRY_TIMEOUT_S", "1.2")  # 120 s
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _feedback_line(r: Run) -> str:
    return r.bridge.tool_responses[-1][1]


async def _to_feedback(r: Run) -> None:
    """Closing spoken and heard, the analysis done, Live asks for the feedback line."""
    await r.to_closing()
    await r.spoken()
    await r.wait_text("[feedback ready]")
    await r.push(ToolCall("fb"))


def _timings(r: Run) -> dict[str, Any]:
    return next(e for e in r.drain() if isinstance(e, dict) and e.get("event") == "timings")


def _ended_before_timings(r: Run) -> None:
    events = [e.get("event") for e in r.drain() if isinstance(e, dict)]
    assert events.count("ended") == 1
    assert events.index("ended") < events.index("timings")


# ---- the analysis has its own timeout --------------------------------------------------------


async def test_a_25s_analysis_times_out_at_lm_timeout_but_not_at_its_own() -> None:
    """The replay: 25 s is over the old 20 s per attempt and under ANALYSIS_TIMEOUT_S."""
    fake.delays["AnalysisV5Output"] = 0.25
    out, t = await run_analyze_timed([], {}, None, spoken=True)
    assert out.spoken_feedback and t.ms >= 250
    with pytest.raises(LMError):
        await run_analyze_timed([], {}, None, spoken=True, timeout_s=0.2)


def test_the_outer_wait_covers_every_in_call_attempt() -> None:
    assert ANALYSIS_RETRIES == 1  # two attempts in the call, one more after it
    assert analysis_budget_s() > (ANALYSIS_RETRIES + 1) * get_settings().ANALYSIS_TIMEOUT_S


async def test_a_25s_analysis_still_gives_the_spoken_feedback() -> None:
    fake.delays["AnalysisV5Output"] = 0.25
    fake.push(AnalysisOutput(summary="full", spoken_feedback=SPOKEN))
    r = await Run(n=1).start()
    await _to_feedback(r)
    assert _feedback_line(r).startswith("Your overall score is")
    assert _feedback_line(r).endswith(SPOKEN)
    assert len(r.hooks.reports) == 1  # saved early, as before
    await r.spoken()
    assert await r.result() == "COMPLETE"
    assert r.hooks.reports[0].analysis.summary == "full"
    s = _timings(r)
    assert s["analysis_ms"] >= 250 and s["analysis_failed"] is False
    assert s["analysis_retry"] is None
    assert s["analysis_input"]["earlier_sessions"] == 0


async def test_session_ending_during_a_slow_analysis_still_keeps_the_report(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The bound in `_end_in_feedback_stage` used to be GRADE_TIMEOUT_S + 3 x LM_TIMEOUT_S."""
    monkeypatch.setenv("GRADE_TIMEOUT_S", "0.05")
    monkeypatch.setenv("LM_TIMEOUT_S", "0.05")  # old bound: 0.2 s, under the analysis
    get_settings.cache_clear()
    fake.delays["AnalysisV5Output"] = 0.3
    fake.push(AnalysisOutput(summary="full", spoken_feedback=SPOKEN))
    r = await Run(n=1).start()
    await r.to_closing()
    await r.spoken()  # closing heard; the analysis is still running
    await r.push(SocketClosed())
    assert await r.result() == "COMPLETE"
    assert [rep.analysis.summary for rep in r.hooks.reports] == ["full"]


# ---- a failed analysis is retried once after the call ----------------------------------------


async def test_failed_analysis_is_retried_after_the_call_and_the_report_is_complete() -> None:
    fake.push(TimeoutError("analysis attempt timed out"), AnalysisV5Output)  # in the call
    fake.push(AnalysisOutput(summary="full", spoken_feedback=SPOKEN))  # the retry
    r = Run(n=1)
    gate = asyncio.Event()
    orig = r.brain.retry_analysis

    async def gated(iid: str) -> Any:
        await gate.wait()
        return await orig(iid)

    r.brain.retry_analysis = gated
    await r.start()
    await _to_feedback(r)
    assert _feedback_line(r) == brain_mod.FEEDBACK_FALLBACK  # spoken feedback fell back
    assert r.hooks.reports == []  # the fallback text is not saved early
    await r.spoken()
    # The page leaves for the report at once and waits for it while the retry runs.
    assert {"event": "ended", "status": "COMPLETE"} in r.drain()
    assert not r.task.done() and r.hooks.statuses[-1] == ("ANALYZING", False)
    gate.set()
    assert await r.result() == "COMPLETE"
    assert [rep.analysis.summary for rep in r.hooks.reports] == ["full"]
    assert r.hooks.reports[0].analysis.spoken_feedback == SPOKEN
    assert r.hooks.statuses[-1] == ("COMPLETE", True)
    timeouts = [c for c in fake.calls if c["schema"] == "AnalysisV5Output"]
    assert len(timeouts) == 2
    s = _timings(r)
    assert s["analysis_failed"] is True and s["analysis_retry"]["ok"] is True
    assert r.events.count({"event": "ended", "status": "COMPLETE"}) == 1


async def test_retry_uses_the_long_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    """In the call 0.7 s is over ANALYSIS_TIMEOUT_S (0.6); after it, under 1.2 s."""
    fake.delays["AnalysisV5Output"] = 0.7
    fake.push(AnalysisOutput(summary="full", spoken_feedback=SPOKEN))
    fake.push(AnalysisOutput(summary="full", spoken_feedback=SPOKEN))
    r = await Run(n=1).start()
    await r.to_closing()
    await r.spoken()
    for _ in range(300):
        if "[feedback ready]" in r.bridge.sent_text:
            break
        await asyncio.sleep(0.01)
    await r.push(ToolCall("fb"))
    assert _feedback_line(r) == brain_mod.FEEDBACK_FALLBACK
    await r.spoken()
    assert await asyncio.wait_for(r.task, 5) == "COMPLETE"
    assert [rep.analysis.summary for rep in r.hooks.reports] == ["full"]
    _ended_before_timings(r)


async def test_retry_failing_too_keeps_the_fallback_report() -> None:
    fake.push(TimeoutError("in the call"), AnalysisV5Output)
    fake.push(TimeoutError("after the call"), AnalysisV5Output)
    r = await Run(n=1).start()
    await _to_feedback(r)
    assert _feedback_line(r) == brain_mod.FEEDBACK_FALLBACK
    await r.spoken()
    assert await r.result() == "COMPLETE"
    assert [rep.analysis.summary for rep in r.hooks.reports] == [FALLBACK_SUMMARY]
    assert r.hooks.statuses[-1] == ("COMPLETE", True)
    s = _timings(r)
    assert s["analysis_failed"] is True and s["analysis_retry"] == {"ok": False, "ms": None}
    _ended_before_timings(r)


async def test_session_ending_after_a_failed_analysis_retries_it() -> None:
    """The candidate leaves after the fallback line was prepared: the retry still runs."""
    fake.push(TimeoutError("in the call"), AnalysisV5Output)
    fake.push(AnalysisOutput(summary="full", spoken_feedback=SPOKEN))
    r = await Run(n=1).start()
    await r.to_closing()
    await r.spoken()
    await r.wait_text("[feedback ready]")
    await r.push(ClientEnd())
    assert await r.result() == "COMPLETE"
    assert [rep.analysis.summary for rep in r.hooks.reports] == ["full"]
    assert r.drain().count({"event": "ended", "status": "COMPLETE"}) == 1


async def test_analysis_ok_in_the_call_is_not_retried() -> None:
    fake.push(AnalysisOutput(summary="full", spoken_feedback=SPOKEN))
    r = await Run(n=1).start()
    await _to_feedback(r)
    await r.spoken()
    assert await r.result() == "COMPLETE"
    assert len([c for c in fake.calls if c["schema"] == "AnalysisV5Output"]) == 1
    assert _timings(r)["analysis_retry"] is None
