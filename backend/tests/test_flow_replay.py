# ruff: noqa: E501  (verbatim interview-log lines as the fixture)
"""The Flow replay tool (Manager task C / AMI-30): parse a log, rebuild context, render flow-v4."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.config import get_settings
from app.models import CheckOutput, FlowOutput, IntroCheckOutput, IntroProfile
from scripts.flow_replay import REFUSAL, main, parse_log, replay, table
from tests.fakes import lm as fake

LOG = """\
2026-10-23 16:45:30.524 INFO  [ws   ] interview=dev-x → {'event': 'say', 'text': "Hi, thanks for joining. I'll be your interviewer today. This is a short mock interview with five general questions. Take your time with each answer. Let's begin. To start, tell me about yourself and what you do.", 'kind': 'greeting', 'redelivered': False}
2026-10-23 16:45:54.516 INFO  [live ] heard user: "My name is Usan and I'm a software engineer."
2026-10-23 16:45:58.816 INFO  [ws   ] interview=dev-x → {'event': 'say', 'text': 'Could you tell me about your recent work?', 'kind': 'follow_up', 'redelivered': False}
2026-10-23 16:46:31.414 INFO  [live ] heard user: "I built HR modules for hospitals."
2026-10-23 16:46:35.850 INFO  [ws   ] interview=dev-x → {'event': 'say', 'text': 'Thanks. Could you tell me about a challenge you faced recently and how you handled it?', 'kind': 'question', 'redelivered': False}
2026-10-23 16:46:35.851 INFO  [ws   ] interview=dev-x → {'event': 'say', 'text': 'Thanks. Could you tell me about a challenge you faced recently and how you handled it?', 'kind': 'question', 'redelivered': True}
2026-10-23 16:47:22.709 INFO  [live ] heard user: "We moved on-prem to a multi-tenant cloud."
2026-10-23 16:48:13.709 INFO  [ws   ] interview=dev-x → {'event': 'say', 'text': 'Thank you. Describe a time you worked with a difficult teammate.', 'kind': 'question', 'redelivered': False}
2026-10-23 16:48:46.346 INFO  [live ] heard user: "My partner wanted a big bang cutover."
2026-10-23 16:49:29.877 INFO  [ws   ] interview=dev-x → {'event': 'say', 'text': "That's all my questions.", 'kind': 'closing', 'redelivered': False}
"""


@pytest.fixture
def log(tmp_path: Path) -> Path:
    p = tmp_path / "2026-10-23T16-45-28_dev-x.log"
    p.write_text(LOG)
    return p


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    monkeypatch.setenv("FLOW_PROMPT", "v4")
    monkeypatch.setenv("CHECK_PROMPT", "v3")
    get_settings.cache_clear()
    fake.reset()
    yield
    fake.reset()
    get_settings.cache_clear()


def test_parse_log_groups_rounds_and_drops_redeliveries(log: Path) -> None:
    blocks = parse_log(log)
    assert [b.kind for b in blocks] == ["greeting", "question", "question"]
    assert [len(b.rounds) for b in blocks] == [2, 1, 1]
    assert (
        blocks[0].answer
        == "My name is Usan and I'm a software engineer. I built HR modules for hospitals."
    )


async def test_replay_renders_flow_v4_with_profile_notes_and_the_account_name(log: Path) -> None:
    fake.push(
        IntroCheckOutput(
            reason="r",
            profile=IntroProfile(name="Usan", current_role="Software engineer"),
            action="ask",
            say="?",
        )
    )
    fake.push(
        IntroCheckOutput(
            reason="r",
            profile=IntroProfile(notable_work=["HR modules for hospitals"]),
            action="done",
            say="",
        )
    )
    fake.push(
        FlowOutput(say="You mentioned the HR modules for hospitals. Tell me about a challenge.")
    )
    fake.push(
        CheckOutput(
            reason="r",
            relevant=True,
            action="move_on",
            say="",
            note="Moved on-prem to a multi-tenant cloud.",
        )
    )
    fake.push(FlowOutput(say="Thinking of the cloud move, tell me about a disagreement."))
    rows, ctx = await replay(log, "Hussain Khan", 1)
    assert (
        ctx["profile"]["name"] == "Hussain"
        and ctx["profile"]["current_role"] == "Software engineer"
    )
    flows = [c["parts"][0] for c in fake.calls if c["schema"] == "FlowOutput"]
    assert "Candidate's name: not given" in flows[0]  # opening + follow-up: too soon
    assert "notable_work: HR modules for hospitals" in flows[0]
    assert (
        '"My name is Usan and I\'m a software engineer. I built HR modules for hospitals."'
        in flows[0]
    )
    assert (
        "Usan"
        not in flows[0]
        .split("What the candidate has told you so far:")[1]
        .split("Questions asked")[0]
    )
    assert "- Q1 (challenge): Moved on-prem to a multi-tenant cloud." in flows[1]
    assert "Candidate's name: Hussain" in flows[1]
    assert (
        rows[0].question == "Q1 challenge (from the intro)" and "hospitals" in rows[0].anchored[0]
    )
    md = table(rows, 1)
    assert md.splitlines()[0].startswith(
        "| log | question | line spoken in the log | new line (run 1)"
    )


async def test_flow_replay_refuses_without_the_owner_flag(
    log: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert not get_settings().ALLOW_REAL_MODEL_CALLS  # conftest: off in tests
    assert await main([str(log)]) == 1
    assert f"{REFUSAL}: set ALLOW_REAL_MODEL_CALLS=1 (owner only)" in capsys.readouterr().err
    assert fake.calls == []  # stopped before any model call
