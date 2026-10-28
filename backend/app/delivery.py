"""AMI-43: "How you sounded" on the report, computed in code from the per-question delivery
metrics (the model never does arithmetic). Every threshold lives here."""

from __future__ import annotations

from typing import Any

# Good bands (inclusive); outside them the band is "watch".
WPM_GOOD = (130.0, 160.0)  # words per minute, word-weighted over answered questions
FILLERS_GOOD_BELOW = 3.0  # filler words per 100 words, word-weighted; good when strictly below
ANSWER_SECONDS_GOOD = (45.0, 90.0)  # average answer length of answered questions
FIRST_WORD_GOOD_UP_TO = 3.0  # average seconds before the first word
FOLLOWUPS_WATCH_ABOVE_SHARE = 0.5  # "watch" when more than half the questions needed a follow-up


def _metrics(q: Any) -> dict[str, Any] | None:
    """A QuestionResult (model or dict) → its metrics dict, or None."""
    m = q.get("metrics") if isinstance(q, dict) else getattr(q, "metrics", None)
    if m is None:
        return None
    return m if isinstance(m, dict) else m.model_dump()


def _band(
    value: float | None, low: float | None, high: float | None, *, strict_high: bool = False
) -> str | None:
    if value is None:
        return None
    if low is not None and value < low:
        return "watch"
    if high is not None and (value >= high if strict_high else value > high):
        return "watch"
    return "good"


def delivery_summary(questions: list[Any]) -> dict[str, Any]:
    ms = [m for m in (_metrics(q) for q in questions) if m is not None]
    answered = [m for m in ms if (m.get("words") or 0) > 0 and (m.get("answer_seconds") or 0) > 0]
    words = sum(m["words"] for m in answered)
    seconds = sum(m["answer_seconds"] for m in answered)
    wpm = round(words / seconds * 60, 1) if seconds > 0 else None
    fillers = (
        round(sum(m.get("fillers_per_100_words", 0) * m["words"] for m in answered) / words, 1)
        if words > 0
        else None
    )
    avg_len = round(seconds / len(answered), 1) if answered else None
    firsts = [m["time_to_first_word_s"] for m in ms if m.get("time_to_first_word_s") is not None]
    first = round(sum(firsts) / len(firsts), 1) if firsts else None
    n = len(questions)
    needed = sum(1 for m in ms if (m.get("followups_needed") or 0) > 0)
    return {
        "words_per_minute": {
            "value": wpm,
            "band": _band(wpm, *WPM_GOOD),
            "good_min": WPM_GOOD[0],
            "good_max": WPM_GOOD[1],
        },
        "fillers_per_100_words": {
            "value": fillers,
            "band": _band(fillers, None, FILLERS_GOOD_BELOW, strict_high=True),
            "good_min": None,
            "good_max": FILLERS_GOOD_BELOW,
        },
        "average_answer_seconds": {
            "value": avg_len,
            "band": _band(avg_len, *ANSWER_SECONDS_GOOD),
            "good_min": ANSWER_SECONDS_GOOD[0],
            "good_max": ANSWER_SECONDS_GOOD[1],
        },
        "time_to_first_word_s": {
            "value": first,
            "band": _band(first, None, FIRST_WORD_GOOD_UP_TO),
            "good_min": None,
            "good_max": FIRST_WORD_GOOD_UP_TO,
        },
        "followups_needed": {
            "value": needed,
            "of": n,
            "band": None
            if n == 0
            else "watch"
            if needed > FOLLOWUPS_WATCH_ABOVE_SHARE * n
            else "good",
        },
    }
