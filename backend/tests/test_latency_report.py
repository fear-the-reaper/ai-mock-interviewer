"""AMI-24: the latency baseline script parses logs and summaries offline (no network)."""

# ruff: noqa: E501  (log fixture lines are verbatim copies of real log records)

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import latency_report as lr

LOG_A = """\
2026-10-22 23:48:19.252 INFO  [live ] connecting model=gemini-3.8-live project=p
2026-10-22 23:48:21.252 INFO  [live ] connected
2026-10-22 23:48:21.597 INFO  [live ] turn=0 next_line called id=call_1 nudge=False eos→tool_call=-ms
2026-10-22 23:48:21.598 INFO  [live ] turn=1 tool_response id=call_1 end=False brain=2ms say="Hi."
2026-10-22 23:48:22.070 DEBUG [live ] gate: turn=1 first audio 471ms after the tool response
2026-10-22 23:48:51.397 INFO  [live ] turn=2 next_line called id=call_2 nudge=False eos→tool_call=271ms
2026-10-22 23:48:51.409 INFO  [lm   ] CheckOutput attempt=1 start model=gemini-3.6-flash parts=2 audio=26.4s temp=0.2 timeout=20s
2026-10-22 23:48:51.463 INFO  [lm   ] FlowOutput attempt=1 start model=gemini-3.6-flash parts=3 audio=26.4s temp=0.2 timeout=20s
2026-10-22 23:48:58.122 INFO  [lm   ] FlowOutput attempt=1 ok 6658ms
2026-10-22 23:48:58.244 INFO  [lm   ] CheckOutput attempt=1 ok 6834ms
2026-10-22 23:48:58.244 INFO  [brain] q=1/5 words=15 audio=26.4s action=follow_up relevant=True check=6835ms flow=6659ms parallel=6836ms reason='r' say='s'
2026-10-22 23:48:58.245 INFO  [live ] turn=3 tool_response id=call_2 end=False brain=6847ms say='s'
2026-10-22 23:48:58.875 DEBUG [live ] gate: turn=3 first audio 630ms after the tool response
2026-10-22 23:49:28.917 INFO  [live ] turn=4 next_line called id=call_3 nudge=False eos→tool_call=257ms
2026-10-22 23:49:28.919 INFO  [lm   ] CheckOutput attempt=1 start model=gemini-3.6-flash parts=2 audio=29.9s temp=0.2 timeout=20s
2026-10-22 23:49:30.000 WARNING [lm   ] CheckOutput attempt=1 fail 1081ms ClientError: 503
2026-10-22 23:49:30.500 INFO  [lm   ] CheckOutput attempt=2 start model=gemini-3.6-flash parts=2 audio=29.9s temp=0.2 timeout=20s
2026-10-22 23:49:36.796 INFO  [lm   ] CheckOutput attempt=2 ok 6296ms
2026-10-22 23:49:36.796 INFO  [brain] q=1/5 words=56 audio=29.9s action=move_on (was follow_up: empty say) relevant=True check=7877ms flow=-1ms parallel=12001ms deadline_hit reason='r' say='s'
2026-10-22 23:49:36.796 INFO  [live ] turn=5 tool_response id=call_3 end=False brain=7880ms say='s'
2026-10-22 23:49:37.257 DEBUG [live ] gate: turn=5 first audio 461ms after the tool response
2026-10-22 23:49:36.797 INFO  [lm   ] GradeOutput attempt=1 start model=gemini-3.6-flash parts=3 audio=56.3s temp=0.0 timeout=60s
2026-10-22 23:49:51.130 INFO  [lm   ] GradeOutput attempt=1 ok 14333ms
2026-10-22 23:55:06.370 INFO  [brain] state ANALYZING→COMPLETE
"""

LOG_B = """\
2026-10-22 22:30:10.492 INFO  [live ] connecting model=gemini-3.8-live project=p
2026-10-22 22:30:13.361 INFO  [live ] connected
2026-10-22 22:30:50.000 INFO  [live ] turn=2 next_line called id=call_9 nudge=False eos→tool_call=4ms
2026-10-22 22:30:50.100 INFO  [lm   ] CheckOutput attempt=1 start model=gemini-2.5-flash parts=2 audio=36.2s temp=0.2 timeout=20s
2026-10-22 22:30:55.100 INFO  [lm   ] CheckOutput attempt=1 ok 5002ms
2026-10-22 22:30:59.996 INFO  [brain] q=1/5 words=29 audio=36.2s input=check:text/flow:precomputed action=follow_up relevant=True check=5002ms flow=5314ms parallel=5474ms reason='r' say='s'
2026-10-22 22:30:59.997 INFO  [live ] turn=3 tool_response id=call_9 end=False brain=5480ms say='s'
2026-10-22 22:31:00.672 DEBUG [live ] gate: turn=3 first audio 675ms after the tool response
2026-10-22 22:32:06.097 INFO  [brain] state SESSION→ABORTED
"""


def _summary(interview: str, waits: list[int]) -> dict[str, object]:
    return {
        "interview_id": interview,
        "status": "COMPLETE",
        "decisions": len(waits),
        "brain_wait_ms": {"n": len(waits), "median": waits[len(waits) // 2], "p90": max(waits)},
        "check_ms": {"n": len(waits), "median": waits[0]},
        "flow_ms": {"n": 0},
        "grade_ms": {"n": 0},
        "analysis_ms": None,
        "eos_to_tool_ms": {"n": 1, "median": 250},
        "response_to_audio_ms": {"n": 1, "median": 600},
    }


@pytest.fixture
def log_dir(tmp_path: Path) -> Path:
    d = tmp_path / "interviews"
    d.mkdir()
    (d / "2026-10-22T23-48-19_dev-aaaa.log").write_text(LOG_A, encoding="utf-8")
    (d / "2026-10-22T23-48-19_dev-aaaa.summary.json").write_text(
        json.dumps(_summary("dev-aaaa", [6836, 12001]))
    )
    (d / "2026-10-22T22-30-10_dev-bbbb.log").write_text(LOG_B, encoding="utf-8")
    (d / "2026-10-22T22-30-10_dev-bbbb.summary.json").write_text(
        json.dumps(_summary("dev-bbbb", [5474]))
    )
    return d


def test_parse_log_decisions_and_live_metrics(log_dir: Path) -> None:
    data = lr.parse_log(log_dir / "2026-10-22T23-48-19_dev-aaaa.log")
    assert data.interview == "dev-aaaa"
    assert data.model == "gemini-3.6-flash"
    assert data.live_model == "gemini-3.8-live"
    assert data.connect_ms == 2000
    assert data.status == "COMPLETE"
    assert len(data.decisions) == 2
    first, second = data.decisions
    assert (first.question, first.audio_s, first.words) == ("q=1/5", 26.4, 15)
    assert (first.check_ms, first.flow_ms, first.wait_ms) == (6835, 6659, 6836)
    assert first.eos_to_tool_ms == 271 and first.response_to_audio_ms == 630
    assert first.kind == "follow_up" and first.first_of_interview
    assert first.perceived_ms == pytest.approx(271 + 6836 + 630)
    assert second.flow_ms is None and second.deadline_hit
    assert second.guarded == "(was follow_up: empty say)"
    assert second.eos_to_tool_ms == 257 and second.response_to_audio_ms == 461
    assert data.deadline_hits == 1 and data.retries == 1 and data.failures == 1
    grade = [c for c in data.calls if c.name == "GradeOutput"]
    assert grade and grade[0].ms == 14333 and grade[0].ok


def test_percentiles_match_app_timings_convention() -> None:
    xs = [5474.0, 6836.0, 12001.0]
    assert lr.percentile(xs, 0.5) == 6836
    assert lr.percentile(xs, 0.9) == 12001
    st = lr.dist(xs)
    assert st == {"n": 3, "avg": 8104, "p50": 6836, "p90": 12001, "max": 12001}
    assert lr.dist([]) == {"n": 0}
    assert lr.pearson([1, 2, 3], [2, 4, 6]) == pytest.approx(1.0)
    assert lr.pearson([1, 2], [2, 4]) is None


def test_report_has_table_distributions_and_summaries(log_dir: Path) -> None:
    md = lr.build_report(log_dir)
    assert "3 Brain decisions" in md
    assert (
        "| dev-aaaa | gemini-3.6-flash | q=1/5 | 26.4 | 15 | 6835 | 6659 | 6836 | 271 | 630 |" in md
    )
    assert (
        "| dev-bbbb | gemini-2.5-flash | q=1/5 | 36.2 | 29 | 5002 | 5314 | 5474 | 4 | 675 |" in md
    )
    assert "| follow_up | first check:text/flow:precomputed |" in md
    # all-group wait row: n=3, p50 6836, p90 12001
    assert "| all | wait (Check ∥ Flow) | 3 | 8104 | 6836 | 12001 | 12001 |" in md
    assert "| gemini-2.5-flash | wait (Check ∥ Flow) | 1 |" in md
    assert "deadline hits: 1; retries: 1; failed attempts: 1" in md
    assert "GradeOutput: n=1" in md
    assert "2026-10-22T23-48-19_dev-aaaa.summary.json | COMPLETE | 2 | 12001 | 12001" in md


def test_main_prints_report_and_rejects_missing_dir(
    log_dir: Path, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    assert lr.main(["--dir", str(log_dir)]) == 0
    assert "## Per-decision table" in capsys.readouterr().out
    assert lr.main(["--dir", str(tmp_path / "nope")]) == 1
