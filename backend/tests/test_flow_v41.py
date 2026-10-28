"""flow-v4.1 (2026-10-24, owner's interview dev-a73adbe7): no "or anywhere else" escape hatch,
no anchor that contradicts the question, the name only at a sentence start (never after an
acknowledgement), varied openings. v4 stays selectable. LM_FAKE only: wording is judged by the
owner with `make flow-replay ALLOW_REAL_MODEL_CALLS=1`.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from app.config import get_settings
from app.lm.flow import name_first, run_flow_input
from app.lm.prompts import flow as p
from app.models import CheckOutput, FlowOutput
from tests.fakes import lm as fake
from tests.test_stages import PCM, intro_out, new_brain, prompts, timing

DOC = Path(__file__).resolve().parents[2] / "docs" / "interview-stages.md"


@pytest.fixture(autouse=True)
def _reset(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("FLOW_PROMPT", "v4.1")  # flow-v5 (AMI-38) is the default since
    monkeypatch.setenv("CHECK_PROMPT", "v3")
    get_settings.cache_clear()
    fake.reset()
    yield
    fake.reset()
    get_settings.cache_clear()


def test_v41_and_v4_stay_selectable_under_the_v5_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FLOW_PROMPT", raising=False)
    get_settings.cache_clear()
    assert get_settings().FLOW_PROMPT == "v5"
    assert p.system_text("v4.1") == p.SYSTEM_TEXT_V41 and p.version_text("v4.1") == "flow-v4.1"
    assert p.system_text("v4") == p.SYSTEM_TEXT_V4 and p.version_text("v4") == "flow-v4"


async def test_v41_renders_with_name_profile_and_notes() -> None:
    await run_flow_input(
        "General interview",
        ["Tell me about yourself."],
        [],
        "Tell me about a challenge you faced recently.",
        b"",
        "Tell me about a disagreement with a teammate.",
        "I built it alone over the summer.",
        input_mode="text",
        name="Hussain",
        profile_lines=["- current_role: building an interview prep product"],
        note_lines=["- Q1 (challenge): works solo on the product"],
        latest_answer="I built it alone over the summer.",
    )
    call = fake.calls[-1]
    assert call["system"] == p.SYSTEM_TEXT_V41
    user = call["parts"][0]
    assert "Candidate's name: Hussain" in user
    assert "- current_role: building an interview prep product" in user
    assert "- Q1 (challenge): works solo on the product" in user
    assert '"I built it alone over the summer."' in user
    assert "Next question to ask (keep its meaning): Tell me about a disagreement" in user


def test_banned_phrases_are_absent_from_the_instruction_examples() -> None:
    text = p.SYSTEM_TEXT_V41
    assert "anywhere else" not in text.replace('never\n  say "there or anywhere else"', "")
    quoted = re.findall(r'"([^"]+)"', text.replace("\n  ", " "))
    examples = [q for q in quoted if len(q.split()) > 4 and "anywhere else" not in q]
    assert len(examples) == 2  # the anchor example and the bridge example
    for ex in examples:
        assert "anywhere else" not in ex and "Got it" not in ex and "Thinking about" not in ex
        assert not ex.startswith(("Got it", "Thinking about"))
    assert "Hussain" not in text  # no real name in the prompt
    assert 'such as "Thanks." or "Okay."' in text.replace("\n", " ")
    # the v4 escape-hatch instruction is gone
    assert 'keep "or anywhere else" style escape hatches' not in text


def test_doc_section_4_4_is_the_v41_text_verbatim() -> None:
    doc = DOC.read_text()
    section = doc[doc.index("### 4.4 Flow (`flow-v4.1`)") :]
    block = section[section.index("```text\n") + len("```text\n") :]
    assert block[: block.index("```")] == p.SYSTEM_TEXT_V41


@pytest.mark.parametrize(
    ("say", "out", "changed"),
    [
        ("Got it. Hussain, tell me about a mistake.", "Hussain, tell me about a mistake.", True),
        ("Thanks. hussain, what drew you here?", "hussain, what drew you here?", True),
        ("Hussain, tell me about a mistake.", "Hussain, tell me about a mistake.", False),
        (
            "You mentioned the product. Hussain, tell me more.",
            "You mentioned the product. Hussain, tell me more.",
            False,
        ),
        ("Got it. Tell me about a mistake.", "Got it. Tell me about a mistake.", False),
    ],
)
def test_name_first(say: str, out: str, changed: bool) -> None:
    assert name_first(say, "Hussain") == (out, changed)
    assert name_first(say, None) == (say, False)


async def test_brain_uses_v41_and_drops_an_acknowledgement_before_the_name() -> None:
    b = new_brain(n=3)
    await b.next_line(b"")  # the greeting uses the name
    fake.push(intro_out("done", current_role="building an interview prep product on my own"))
    fake.push(FlowOutput(say="What was a recent challenge in that work?"))
    await b.next_line(PCM, transcript_words=9, timing=timing("I build a prep product on my own."))
    flow = [c for c in fake.calls if c["schema"] == "FlowOutput"][-1]
    assert flow["system"] == p.SYSTEM_TEXT_V41
    assert "current_role: building an interview prep product on my own" in flow["parts"][0]
    move_on = CheckOutput(reason="answered", relevant=True, action="move_on", say="", note="")
    fake.push(move_on.model_copy(update={"note": "Works solo on the product."}))
    fake.push(FlowOutput(say="Okay. How would you make a payment endpoint safe to retry?"))
    await b.next_line(PCM, transcript_words=8, timing=timing("A tricky deploy bug."))
    fake.push(move_on)
    fake.push(FlowOutput(say="Got it. Hussain, tell me about a time you disagreed with someone."))
    line = await b.next_line(PCM, transcript_words=8, timing=timing("Idempotency keys."))
    last = prompts("FlowOutput")[-1]
    assert "Works solo on the product." in last  # the note from question 1 reaches Flow
    assert "Candidate's name: Hussain" in last  # the spacing rule allows it on this line
    assert line.say == "Hussain, tell me about a time you disagreed with someone."
