"""AMI-26: live-path thinking budget, token usage logging, run config in the summary."""

from __future__ import annotations

import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app.config import get_settings
from app.lm import client
from app.lm.analyze import run_analyze
from app.lm.check import run_check_input
from app.lm.flow import run_flow_input
from app.lm.grade import run_grade_timed
from app.models import CheckOutput, load_bank, load_rubric
from app.timings import Decision, Timings
from scripts.latency_report import parse_log
from tests.fakes import lm as fake

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
PCM_1S = b"\x00\x01" * 16000
TX = "I would use a token bucket per API key and share the counters in Redis."


@pytest.fixture(autouse=True)
def _reset():
    fake.reset()
    yield
    fake.reset()


def budgets(schema: str) -> list[Any]:
    return [c["thinking_budget"] for c in fake.calls if c["schema"] == schema]


async def test_live_path_calls_get_budget_zero_and_grading_does_not():
    bank = load_bank(SAMPLES / "bank.json")
    rubric = load_rubric(SAMPLES / "rubric.json")
    q = bank.questions[0]
    await run_check_input(q, q.text, [], PCM_1S, TX)
    await run_check_input(q, q.text, [], PCM_1S * 10, None)  # audio fallback path
    await run_flow_input("B", [q.text], [], q.text, PCM_1S, "next?", TX)
    await run_flow_input("B", [q.text], [], q.text, b"", "next?", None, speculative=True)
    await run_grade_timed(q, q.text, [], rubric, [PCM_1S])
    await run_analyze([], {}, None)
    assert budgets("CheckOutput") == [0, 0]
    assert budgets("FlowOutput") == [0, 0]
    assert budgets("GradeOutput") == [None]
    assert budgets("AnalysisOutput") == [None]


async def test_budget_minus_one_keeps_model_default(monkeypatch):
    monkeypatch.setenv("LIVE_THINKING_BUDGET", "-1")
    get_settings.cache_clear()
    assert client.live_thinking_budget() is None
    q = load_bank(SAMPLES / "bank.json").questions[0]
    await run_check_input(q, q.text, [], PCM_1S, TX)
    assert budgets("CheckOutput") == [None]


class _StubModels:
    def __init__(self) -> None:
        self.configs: list[Any] = []

    async def generate_content(self, *, model: str, contents: Any, config: Any) -> Any:
        self.configs.append(config)
        return SimpleNamespace(
            text='{"reason": "r", "relevant": true, "action": "move_on", "say": ""}',
            usage_metadata=SimpleNamespace(
                prompt_token_count=412, thoughts_token_count=None, candidates_token_count=37
            ),
        )


async def test_real_path_sends_thinking_config_and_reads_usage(monkeypatch, caplog):
    monkeypatch.setenv("LM_FAKE", "0")
    get_settings.cache_clear()
    models = _StubModels()
    stub = SimpleNamespace(aio=SimpleNamespace(models=models))

    async def get_stub() -> Any:
        return stub

    monkeypatch.setattr(client, "_get_client", get_stub)
    with caplog.at_level(logging.INFO, logger="app.lm"):
        out, t = await client.call_timed("sys", ["hi"], CheckOutput, 0.2, thinking_budget=0)
    assert out.action == "move_on"
    assert models.configs[0].thinking_config.thinking_budget == 0
    assert (t.prompt_tokens, t.thought_tokens, t.output_tokens) == (412, 0, 37)
    assert "thinking=0" in caplog.text and "tokens prompt=412 thought=0 out=37" in caplog.text

    await client.call_timed("sys", ["hi"], CheckOutput, 0.0)
    assert models.configs[1].thinking_config is None  # grading/analysis: model default


def test_model_warning_for_excluded_flash(monkeypatch, caplog):
    monkeypatch.setenv("LM_MODEL", "gemini-3.7-flash")
    get_settings.cache_clear()
    with caplog.at_level(logging.WARNING, logger="app.lm"):
        client.check_model_choice()
    assert "excluded from the live path" in caplog.text


def test_timings_summarise_thought_tokens():
    tm = Timings()
    for c, f in ((0, 0), (12, None), (None, 4)):
        tm.decisions.append(
            Decision(
                question_id="q",
                action="move_on",
                parallel_ms=1000,
                check_ms=900,
                flow_ms=800,
                audio_s=10.0,
                words=20,
                check_thought_tokens=c,
                flow_thought_tokens=f,
                check_prompt_tokens=400,
            )
        )
    s = tm.summary()
    assert s["check_thought_tokens"]["n"] == 2 and s["check_thought_tokens"]["max"] == 12
    assert s["flow_thought_tokens"]["n"] == 2
    assert "thought tokens: check" in tm.format_block()


def test_latency_report_reads_thought_tokens(tmp_path: Path):
    log = tmp_path / "2026-10-23T18-00-00_dev-cccc.log"
    log.write_text(
        "2026-10-23 18:00:01.000 INFO  [live ] turn=2 next_line called id=call_1 nudge=False "
        "eos→tool_call=4ms\n"
        "2026-10-23 18:00:02.400 INFO  [brain] q=1/5 words=29 audio=12.0s "
        "input=check:text/flow:text action=move_on relevant=True check=1390ms flow=1410ms "
        "parallel=1420ms thought=check:0/flow:0 reason='r' say='s'\n",
        encoding="utf-8",
    )
    rows = parse_log(log).decisions
    assert len(rows) == 1 and rows[0].check_thought == 0 and rows[0].flow_thought == 0
    assert rows[0].wait_ms == 1420
