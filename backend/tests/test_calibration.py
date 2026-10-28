"""Grading regression set (AMI-20).

`test_spec_*` always run (no model). The rest run only with CALIBRATE=1 against the real model
(`make calibrate`): every clip is re-graded at temperature 0 and must score inside its range.
"""

from __future__ import annotations

import json
import os
import wave
from pathlib import Path
from typing import Any

import pytest

from app.config import get_settings
from app.lm.check import run_check
from app.lm.grade import run_grade
from app.models import load_bank, load_rubric

ROOT = Path(__file__).resolve().parents[2]
CAL = ROOT / "calibration"
SPEC = CAL / "expected.json"
# Real model calls: `make calibrate` with the owner's explicit ALLOW_REAL_MODEL_CALLS=1 only.
CALIBRATE = os.environ.get("CALIBRATE") == "1" and os.environ.get("ALLOW_REAL_MODEL_CALLS") == "1"


def _spec() -> dict[str, Any]:
    return json.loads(SPEC.read_text())


def _pcm(name: str) -> bytes:
    with wave.open(str(CAL / "clips" / name), "rb") as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, 16000), name
        return w.readframes(w.getnframes())


def _entries() -> list[Any]:
    if not SPEC.exists():
        return []
    return [pytest.param(e, id=e["file"]) for e in _spec()["clips"]]


def _question(e: dict[str, Any]) -> tuple[Any, Any]:
    bank = load_bank(ROOT / e["bank"])
    rubric = load_rubric(ROOT / e["rubric"])
    return next(q for q in bank.questions if q.id == e["question_id"]), rubric


# ---- always-on spec checks (no model) -----------------------------------------------------


def test_spec_has_at_least_ten_well_formed_clips() -> None:
    spec = _spec()
    assert len(spec["clips"]) >= 10
    assert spec["model"] and spec["prompt_versions"]["grade"]
    for e in spec["clips"]:
        q, rubric = _question(e)
        assert set(e["ranges"]) == {c.id for c in rubric.criteria}, e["file"]
        for cid, (lo, hi) in e["ranges"].items():
            assert 1 <= lo <= hi <= 5, (e["file"], cid)
        assert e["text"].strip(), e["file"]


def test_spec_clips_exist_as_16k_mono_wav() -> None:
    total = 0.0
    for e in _spec()["clips"]:
        path = CAL / "clips" / e["file"]
        assert path.exists(), e["file"]
        with wave.open(str(path), "rb") as w:
            assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, 16000), e[
                "file"
            ]
            secs = w.getnframes() / 16000
        assert 2 <= secs <= 60, (e["file"], secs)
        total += secs
    assert total <= 300, total


def test_spec_covers_both_banks_and_the_scale() -> None:
    clips = _spec()["clips"]
    assert sum("general-bank" in e["bank"] for e in clips) >= 6
    assert sum("samples/bank.json" in e["bank"] for e in clips) >= 3
    assert any(e.get("relevant") is False for e in clips)
    assert any(e.get("action") == "move_on" for e in clips)
    highs = [e for e in clips if max(hi for _, hi in e["ranges"].values()) == 5]
    lows = [e for e in clips if min(lo for lo, _ in e["ranges"].values()) == 1]
    assert highs and lows


# ---- gated: real model ---------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _real_model_when_calibrating(monkeypatch: pytest.MonkeyPatch) -> None:
    """conftest's autouse fixture forces LM_FAKE=1 for every test; undo it for the gated run."""
    if CALIBRATE:
        monkeypatch.setenv("LM_FAKE", "0")
        get_settings.cache_clear()
        # The shared genai client is bound to the event loop it was created on; pytest gives
        # every test a new loop, so a cached client fails its first attempt with "Event loop is
        # closed" and only the retry succeeds. Start each calibration test with a fresh client.
        from app.lm import client as lm_client

        monkeypatch.setattr(lm_client, "_client", None)


@pytest.fixture(scope="module")
def real_model() -> Any:
    if not CALIBRATE:
        pytest.skip("real model calls: make calibrate ALLOW_REAL_MODEL_CALLS=1 (owner only)")
    return None


@pytest.mark.skipif(
    not CALIBRATE, reason="real model calls: make calibrate ALLOW_REAL_MODEL_CALLS=1 (owner only)"
)
@pytest.mark.parametrize("entry", _entries())
async def test_grade_within_expected_range(real_model: Any, entry: dict[str, Any]) -> None:
    question, rubric = _question(entry)
    out = await run_grade(question, question.text, [], rubric, [_pcm(entry["file"])])
    scores = {c.id: c.score for c in out.criteria}
    failures = [
        f"{cid}={scores[cid]} not in [{lo},{hi}]"
        for cid, (lo, hi) in entry["ranges"].items()
        if not lo <= scores[cid] <= hi
    ]
    for kp in entry.get("covered_includes", []):
        if kp not in out.covered_points:
            failures.append(f"covered_points missing {kp!r}")
    print(f"\n{entry['file']}: {scores} anchor={entry.get('anchor')}")
    assert not failures, f"{entry['file']}: " + "; ".join(failures)


@pytest.mark.skipif(
    not CALIBRATE, reason="real model calls: make calibrate ALLOW_REAL_MODEL_CALLS=1 (owner only)"
)
@pytest.mark.parametrize(
    "entry", [p for p in _entries() if "relevant" in p.values[0] or "action" in p.values[0]]
)
async def test_check_decision_matches(real_model: Any, entry: dict[str, Any]) -> None:
    question, _ = _question(entry)
    out = await run_check(question, question.text, [], _pcm(entry["file"]))
    print(f"\n{entry['file']}: relevant={out.relevant} action={out.action} reason={out.reason!r}")
    if "relevant" in entry:
        assert out.relevant is entry["relevant"], f"{entry['file']}: reason={out.reason!r}"
    if "action" in entry:
        assert out.action == entry["action"], f"{entry['file']}: reason={out.reason!r}"


@pytest.mark.skipif(
    not CALIBRATE, reason="real model calls: make calibrate ALLOW_REAL_MODEL_CALLS=1 (owner only)"
)
async def test_check_transcript_mode_agrees_with_audio(real_model: Any) -> None:
    """AMI-26: Check on the transcript (the live path since AMI-25) with the live-path thinking
    budget, against Check on the audio, for every clip. Fails when the transcript's relevance
    contradicts a pinned value, or when relevance differs and the action differs too; a split on
    a same-action "I don't know" close is reported only. Action agreement is printed, since the
    latency report saw the two inputs pick different actions on the same answer."""
    from app.lm.check import run_check_input
    from app.lm.client import live_thinking_budget

    rows: list[tuple[str, bool, str, bool, str]] = []
    problems: list[str] = []
    notes: list[str] = []
    for e in _spec()["clips"]:
        question, _ = _question(e)
        pcm = _pcm(e["file"])
        audio, _, used_a = await run_check_input(
            question, question.text, [], pcm, None, input_mode="audio"
        )
        text, _, used_t = await run_check_input(
            question, question.text, [], pcm, e["text"], input_mode="text"
        )
        assert (used_a, used_t) == ("audio", "text"), e["file"]
        rows.append((e["file"], audio.relevant, audio.action, text.relevant, text.action))
        if "relevant" in e and text.relevant is not e["relevant"]:
            problems.append(f"{e['file']}: text relevant={text.relevant}, expected {e['relevant']}")
        elif audio.relevant != text.relevant:
            # A relevance split with the same move_on action (an "I don't know" close) has the
            # same outcome under the document: the lowest score either way. Anything else changes
            # what is kept for grading or what is asked next, and fails.
            same_close = audio.action == text.action == "move_on"
            note = f"{e['file']}: relevant audio={audio.relevant} text={text.relevant}"
            if same_close:
                notes.append(note + " (both move_on: same lowest-score close, reported only)")
            else:
                problems.append(note + f" with actions {audio.action}/{text.action}")
    agree = sum(r[2] == r[4] for r in rows)
    print(f"\nCheck transcript vs audio, thinking budget={live_thinking_budget()}")
    print(f"{'clip':<30} {'audio':<20} {'text':<20}")
    for f, ar, aa, tr, ta in rows:
        mark = "" if aa == ta else "  <- action differs"
        print(f"{f:<30} {f'{ar}/{aa}':<20} {f'{tr}/{ta}':<20}{mark}")
    for n in notes:
        print(n)
    print(
        f"action agreement {agree}/{len(rows)}; relevance splits reported {len(notes)}, "
        f"failing {len(problems)}"
    )
    assert not problems, "; ".join(problems)
