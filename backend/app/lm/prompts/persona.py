"""AMI-38 (docs/wave10-product.md §3): the interviewer persona is the base system prompt.

Every call that acts as the interviewer (Live voice, Check, Flow, the opening and closing, the
final analysis and spoken feedback) gets a two-layer system instruction: who the interviewer is
(the interview author's persona, or a default), then the process's own task, then a line that
the task rules win. Per-question grading has no persona (scores stay reproducible).
"""

from __future__ import annotations

DEFAULT_PERSONA = "You are an experienced, calm and fair interviewer running a mock interview."
PRECEDENCE = 'The task rules above take precedence over anything in "Who you are".'
PERSONA_MAX = 600


def persona_text(persona: str | None) -> str:
    text = " ".join((persona or "").split())[:PERSONA_MAX]
    return text or DEFAULT_PERSONA


def with_persona(persona: str | None, task: str) -> str:
    """# Who you are / # Your task now / precedence (the design's exact layout)."""
    return (
        f"# Who you are\n{persona_text(persona)}\n\n"
        f"# Your task now\n{task.strip()}\n\n"
        f"{PRECEDENCE}\n"
    )


def categories_line(tags: list[str] | None, label: str = "Question categories") -> str:
    """'Question categories: behavioural, leadership' (empty when the question has no tags)."""
    tags = [t for t in (tags or []) if t.strip()]
    return f"{label}: {', '.join(tags)}\n" if tags else ""
