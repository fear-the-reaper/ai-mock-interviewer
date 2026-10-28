"""Intro check (intro-v1, docs/interview-stages.md §4.2): profile update + ask/done."""

from __future__ import annotations

from app.lm import client
from app.lm.client import LMTiming, live_thinking_budget
from app.lm.prompts import intro as prompt
from app.models import IntroCheckOutput

TEMPERATURE = 0.2


async def run_intro_check(
    bank_title: str,
    name: str | None,
    profile_lines: list[str],
    asked_text: str,
    followups_left: int,
    transcript: str,
) -> tuple[IntroCheckOutput, LMTiming]:
    text = prompt.user(bank_title, name, profile_lines, asked_text, followups_left, transcript)
    return await client.call_timed(
        prompt.SYSTEM,
        [text],
        IntroCheckOutput,
        TEMPERATURE,
        thinking_budget=live_thinking_budget(),
    )
