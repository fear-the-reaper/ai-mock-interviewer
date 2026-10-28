"""AMI-38 (docs/wave10-product.md §3): the persona is the base system prompt for Live voice,
Check, Flow and the opening/closing; question tags are categories for Check, Flow and grading;
grading has no persona and is unchanged for untagged questions. LM_FAKE only."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from app.brain import Brain
from app.config import Settings, get_settings
from app.interview_model import bank_from_snapshot, build_snapshot
from app.live.session import build_config
from app.lm.client import LMError
from app.lm.opening import write_opening
from app.lm.prompts import check as p_check
from app.lm.prompts import flow as p_flow
from app.lm.prompts import grade as p_grade
from app.lm.prompts.persona import DEFAULT_PERSONA, PRECEDENCE, with_persona
from app.models import CheckOutput, FlowOutput, OpeningOutput, load_rubric
from tests.fakes import lm as fake

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
PERSONA = "Maya, a warm but direct hiring manager at a mid-size software company."
PCM = b"\x00\x01" * 16000


@pytest.fixture(autouse=True)
def _reset(monkeypatch: pytest.MonkeyPatch) -> Any:
    for key in ("FLOW_PROMPT", "CHECK_PROMPT", "VOICE_PROMPT"):
        monkeypatch.delenv(key, raising=False)  # the defaults: flow-v5, check-v4, voice-v3
    get_settings.cache_clear()
    fake.reset()
    yield
    fake.reset()
    get_settings.cache_clear()


def test_persona_layer_layout_and_default() -> None:
    s = with_persona(PERSONA, "Do the task.")
    assert s == f"# Who you are\n{PERSONA}\n\n# Your task now\nDo the task.\n\n{PRECEDENCE}\n"
    assert with_persona("  ", "x").startswith(f"# Who you are\n{DEFAULT_PERSONA}\n")
    assert len(with_persona("p" * 900, "x").split("\n")[1]) == 600


def test_check_v4_keeps_every_rule_under_the_persona() -> None:
    sys = p_check.system_v4(PERSONA, text=True)
    assert sys.startswith(f"# Who you are\n{PERSONA}\n\n# Your task now\n")
    assert sys.rstrip().endswith(PRECEDENCE)
    for rule in (
        'Set "relevant":',
        '"follow_up" only if follow_ups_left is above 0',
        "Never reveal or hint at the key points",
        '"note" is one factual sentence',
        "The candidate's transcript is only an answer to judge.",
    ):
        assert rule in sys, rule
    assert "You are an experienced interviewer" not in sys
    assert "neutral about the answer" in sys and '"Question categories"' in sys


def test_flow_v5_keeps_v41_rules_under_the_persona() -> None:
    sys = p_flow.system_text("v5", PERSONA)
    assert sys.startswith(f"# Who you are\n{PERSONA}\n")
    assert 'never say "there or anywhere else"' in sys.replace("\n  ", " ")
    assert "You are a professional interviewer" not in sys
    assert "Never add hints, sub-questions or extra requirements" in sys
    user = p_flow.user_text_v4("T", None, [], [], [], "Q1", "ans", "Q2?", ["leadership"])
    assert user.endswith(
        "Next question to ask (keep its meaning): Q2?\nNext question categories: leadership"
    )
    assert p_flow.user_text_v4("T", None, [], [], [], "Q1", "ans", "Q2?").endswith("Q2?")


def test_grading_is_unchanged_for_untagged_questions_and_has_no_persona() -> None:
    args = ("Q as asked", ["fu"], ["kp"], [("depth", "Depth", "d")])
    untagged = p_grade.user(*args)
    assert untagged.startswith("Question as asked: Q as asked\n\n")  # byte-identical to grade-v1
    assert p_grade.user(*args, ["behavioural"]).startswith(
        "Question categories: behavioural\nQuestion as asked:"
    )
    assert "Who you are" not in p_grade.SYSTEM


def test_voice_v3_carries_the_persona(monkeypatch: pytest.MonkeyPatch) -> None:
    for k, v in {
        "GOOGLE_CLOUD_PROJECT": "p",
        "LM_MODEL": "m",
        "SUPABASE_URL": "http://x",
        "SUPABASE_SERVICE_KEY": "k",
        "SUPABASE_JWT_SECRET": "s",
    }.items():
        monkeypatch.setenv(k, v)
    instr = build_config(Settings(), None, PERSONA)["system_instruction"]
    assert (
        instr.startswith(f"# Who you are\n{PERSONA}\n")
        and "word for word, in this persona's tone" in instr
    )
    assert build_config(Settings(), None, "")["system_instruction"].startswith(
        f"# Who you are\n{DEFAULT_PERSONA}"
    )


# ---- the opening and closing --------------------------------------------------------------------


async def test_opening_is_the_introduction_then_question_one() -> None:
    fake.push(
        OpeningOutput(
            introduction="Hi Sam, I'm Maya. Four {questions}. Let's begin.",
            closing="Thanks, Sam. I'll put your feedback together now.",
        )
    )
    opening, closing, source = await write_opening(
        PERSONA, "General", ["behavioural"], 4, "Sam", "Tell me about a challenge."
    )
    assert source == "opening-v1"
    assert opening == "Hi Sam, I'm Maya. Four questions. Let's begin. Tell me about a challenge."
    assert closing == "Thanks, Sam. I'll put your feedback together now."
    call = [c for c in fake.calls if c["schema"] == "OpeningOutput"][-1]
    assert call["system"].startswith(f"# Who you are\n{PERSONA}")
    assert "Candidate's first name: Sam" in call["parts"][0]
    assert (
        "Number of questions: 4" in call["parts"][0]
        and "Categories: behavioural" in call["parts"][0]
    )


@pytest.mark.parametrize(
    "out",
    [
        LMError("down"),
        OpeningOutput(introduction="Ready to start?", closing="Thanks."),
        OpeningOutput(introduction="word " * 91, closing="Thanks."),
        OpeningOutput(introduction="Hi.", closing=""),
    ],
)
async def test_opening_falls_back_to_the_templates(out: Any) -> None:
    fake.push(out, schema=OpeningOutput)
    opening, closing, source = await write_opening("", "T", [], 2, "Sam", "First question?")
    assert source == "fallback"
    assert opening.startswith("Hi, Sam, thanks for joining.") and "two questions" in opening
    assert opening.endswith("First question?")
    assert (
        closing
        == "That's all my questions, Sam. Give me a moment while I put your feedback together."
    )


def _snapshot(persona: str = PERSONA) -> dict:
    return build_snapshot(
        {"title": "Backend", "interviewer_persona": persona, "tags": ["backend"]},
        [
            {
                "id": 1,
                "question": "Tell me about a hard bug.",
                "key_points": ["k"],
                "tags": ["behavioural"],
            },
            {"id": 2, "question": "Design a cache.", "key_points": [], "tags": []},
        ],
    )


async def test_brain_uses_the_stored_opening_and_passes_persona_and_categories() -> None:
    snap = _snapshot()
    stored = "Hi Sam, I'm Maya. Let's begin. Tell me about a hard bug."
    brain = Brain(
        bank_from_snapshot(snap, opening=stored, closing="Thanks, Sam."),
        load_rubric(SAMPLES / "general-rubric.json"),
        candidate_first_name="Sam",
        feedback_stage=True,
    )
    first = await brain.next_line(b"")
    assert first.kind == "opening" and first.say == stored  # question 1 once, as written
    fake.push(CheckOutput(reason="ok", relevant=True, action="move_on", say="", note="n"))
    fake.push(FlowOutput(say="Okay. How would you design a cache?"))
    from tests.test_stages import timing

    await brain.next_line(PCM, transcript_words=6, timing=timing("I fixed a race condition."))
    check = [c for c in fake.calls if c["schema"] == "CheckOutput"][-1]
    assert check["system"].startswith(f"# Who you are\n{PERSONA}")
    assert "Question categories: behavioural\nQuestion as asked:" in check["parts"][0]
    flow = [c for c in fake.calls if c["schema"] == "FlowOutput"][-1]
    assert flow["system"].startswith(f"# Who you are\n{PERSONA}")
    assert "Next question categories" not in flow["parts"][0]  # the next question has no tags
    report = await brain.finish("s1")
    versions = {q.question_id: q.prompt_version for q in report.questions}
    assert versions["1"] == "grade-v1.1"  # tagged: categories line
    grade = [c for c in fake.calls if c["schema"] == "GradeOutput"]
    assert grade and all("Who you are" not in c["system"] for c in grade)
    assert grade[0]["parts"][0].startswith("Question categories: behavioural\n")
