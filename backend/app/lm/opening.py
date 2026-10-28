"""AMI-38: the persona-written opening and closing of a session, one Flash call at `POST
/sessions` (before the candidate joins, so no latency during the call). The opening is the
model's introduction followed by question 1 exactly as written; the closing leads into the spoken
feedback. Any failure, or text that breaks the rules, falls back to the built-in templates."""

from __future__ import annotations

import re

from app.interview_model import DEFAULT_CLOSING, DEFAULT_OPENING
from app.lm import client
from app.lm.client import LMError
from app.lm.prompts import opening as prompt
from app.log import get_logger
from app.models import OpeningOutput, render_template

log = get_logger("lm")

TEMPERATURE = 0.4
TIMEOUT_S = 10.0
INTRO_MAX_WORDS = 90
CLOSING_MAX_WORDS = 45


def _clean(text: str) -> str:
    """Spoken text only: no braces (template syntax), markdown symbols or extra spaces."""
    return " ".join(re.sub(r"[{}*#`_\[\]]", "", text).split())


def fallback(first_name: str | None, question_count: int, first_question: str) -> tuple[str, str]:
    opening = render_template(DEFAULT_OPENING, name=first_name, question_count=question_count)
    return f"{opening} {first_question}", render_template(DEFAULT_CLOSING, name=first_name)


async def write_opening(
    persona: str | None,
    title: str,
    tags: list[str],
    question_count: int,
    first_name: str | None,
    first_question: str,
) -> tuple[str, str, str]:
    """Returns (opening, closing, source): source is "opening-v1" or "fallback"."""
    try:
        out, t = await client.call_timed(
            prompt.system(persona),
            [prompt.user(title, tags, question_count, first_name, first_question)],
            OpeningOutput,
            TEMPERATURE,
            timeout_s=TIMEOUT_S,
            retries=1,
        )
    except LMError as e:
        log.warning("opening-v1 failed, using the templates: %s", e)
        return (*fallback(first_name, question_count, first_question), "fallback")
    intro, closing = _clean(out.introduction), _clean(out.closing)
    problem = None
    if not intro or len(intro.split()) > INTRO_MAX_WORDS:
        problem = f"introduction has {len(intro.split())} words"
    elif "?" in intro:
        problem = "introduction asks a question"
    elif not closing or len(closing.split()) > CLOSING_MAX_WORDS:
        problem = f"closing has {len(closing.split())} words"
    if problem:
        log.warning("opening-v1 output rejected (%s), using the templates: %r", problem, out)
        return (*fallback(first_name, question_count, first_question), "fallback")
    log.info("opening-v1 ok %dms intro=%r closing=%r", t.ms, intro, closing)
    return f"{intro} {first_question}", closing, prompt.PROMPT_VERSION
