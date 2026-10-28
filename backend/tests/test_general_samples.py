"""General-purpose interview content (owner request, 2026-10-22): validates, is the dev default."""

from pathlib import Path

from app.config import Settings
from app.models import load_bank, load_rubric

BACKEND = Path(__file__).resolve().parents[1]


def test_general_bank_and_rubric_validate() -> None:
    bank = load_bank(BACKEND / "samples/general-bank.json")
    rubric = load_rubric(BACKEND / "samples/general-rubric.json")
    assert bank.title == "General interview" and len(bank.questions) == 5
    assert [q.id for q in bank.questions] == [
        "about-you",
        "challenge",
        "disagreement",
        "mistake",
        "why-this",
    ]
    assert all(len(q.key_points) >= 3 for q in bank.questions)
    assert [c.id for c in rubric.criteria] == [
        "relevance",
        "structure",
        "reflection",
        "communication",
    ]
    assert rubric.criteria[0].weight == 2


def test_dev_content_defaults_to_general_set(monkeypatch) -> None:
    monkeypatch.delenv("DEV_BANK", raising=False)
    monkeypatch.delenv("DEV_RUBRIC", raising=False)
    s = Settings(_env_file=None)
    assert s.DEV_BANK.endswith("general-bank-v2.json")
    assert s.DEV_RUBRIC.endswith("general-rubric.json")
    from app.routes.dev import dev_content_paths

    bank, rubric = dev_content_paths()
    assert bank.exists() and rubric.exists()
