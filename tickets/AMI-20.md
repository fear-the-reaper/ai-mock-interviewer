Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md

# AMI-20: Calibration set (10+ graded clips) + `make calibrate` (3 pts, blocked by: AMI-07)

**Agent:** test-automator · **Wave:** 6 · **Risk:** Medium

## Summary

A regression set for grading: at least ten recorded answer clips, each tied to a sample-bank question with an expected score range per rubric criterion, and a `make calibrate` target that re-grades every clip with the real model at temperature 0 and fails if any score leaves its range. It runs after every prompt change (the document's mitigation for "the same answer scores differently on different runs"). It is QA-owned and never runs as part of `make test`.

## Implementation Steps

1. **Record the clips** into `calibration/clips/` (WAV, 16 kHz, mono, 16-bit; use the AMI-07 naming convention `<question_id>[-n].wav` but one clip per entry here). Cover the five sample questions with at least two clips each spanning the scale, e.g.:

   | File | Intent | Expected depth | tradeoffs | clarity |
   |---|---|---|---|---|
   | `rate-limiter-strong.wav` | All three key points, says why token bucket, concise | 4–5 | 3–5 | 4–5 |
   | `rate-limiter-weak.wav` | "Count requests in memory", no 429, rambling | 1–2 | 1–2 | 1–3 |
   | `rate-limiter-dont-know.wav` | "I don't know" | 1–1 | 1–1 | 1–2 |
   | `idempotent-api-strong.wav` | Idempotency keys, stored results, retries | 4–5 | 3–5 | 3–5 |
   | `idempotent-api-partial.wav` | Keys only, nothing on storage | 2–3 | 1–3 | 3–5 |
   | `db-index-strong.wav` | B-tree vs hash, composite order, write cost | 4–5 | 4–5 | 3–5 |
   | `db-index-wrong.wav` | Confident but wrong (hash index for range queries) | 1–2 | 1–2 | 2–4 |
   | `caching-strong.wav` | Cache-aside, TTL + invalidation, stampede | 4–5 | 3–5 | 3–5 |
   | `caching-offtopic.wav` | Talks about CDN pricing | 1–1 | 1–2 | 1–3 |
   | `queue-retries-strong.wav` | At-least-once, backoff+jitter, DLQ | 4–5 | 3–5 | 4–5 |
   | `queue-retries-partial.wav` | Retries forever, no DLQ | 2–3 | 1–3 | 2–4 |

   Record them with a real voice (any team member; a TTS voice is acceptable if noted in `QA_REPORT.md`). Clip scripts go in `calibration/scripts.md` so they can be re-recorded.

2. **`calibration/expected.json`**
   ```json
   {
     "bank": "backend/samples/bank.json",
     "rubric": "backend/samples/rubric.json",
     "clips": [
       {"file": "rate-limiter-strong.wav", "question_id": "rate-limiter",
        "ranges": {"depth": [4, 5], "tradeoffs": [3, 5], "clarity": [4, 5]},
        "covered_includes": ["Token bucket or sliding window"]},
       {"file": "rate-limiter-dont-know.wav", "question_id": "rate-limiter",
        "ranges": {"depth": [1, 1], "tradeoffs": [1, 1], "clarity": [1, 2]},
        "relevant": false}
     ]
   }
   ```
   Fields: `ranges` (inclusive, per criterion id, required), `covered_includes` (optional key points that must appear in `covered_points`), `relevant` (optional; when false, Check must return `relevant=false`, which the CLI path turns into `no_answer`).

3. **`backend/tests/test_calibration.py`** — skipped unless `CALIBRATE=1`; uses the real model (`LM_FAKE=0`), grades each clip directly with `run_grade` (not the whole interview, so one failure doesn't hide others), and also runs `run_check` for entries with `relevant` set.

4. **`make calibrate`** (already in the Makefile from AMI-01) runs `CALIBRATE=1 LM_FAKE=0 python -m pytest -q tests/test_calibration.py`. Update the recipe to export `LM_FAKE=0` and print a summary table at the end (pytest `-rA`).

5. **Document** in README: when to run it (after every change under `app/lm/prompts/`), that it costs real model calls, and how to add a clip.

## Files to Modify

| File | Action | Description |
|------|--------|-------------|
| `calibration/clips/*.wav` | Create | ≥10 recorded answers |
| `calibration/scripts.md` | Create | What each clip says |
| `calibration/expected.json` | Create | Expected ranges per clip |
| `backend/tests/test_calibration.py` | Create | Regression test (gated) |
| `Makefile` | Modify | `calibrate` recipe sets `CALIBRATE=1 LM_FAKE=0` |
| `README.md` | Modify | Calibration section |

## Tests

### File: `backend/tests/test_calibration.py`

```python
"""Grading regression set. Runs only with CALIBRATE=1 and real model access (LM_FAKE=0)."""
import json
import os
import wave
from pathlib import Path

import pytest

from app.config import get_settings
from app.lm.check import run_check
from app.lm.grade import run_grade
from app.models import load_bank, load_rubric

ROOT = Path(__file__).resolve().parents[2]
CAL = ROOT / "calibration"

pytestmark = pytest.mark.skipif(os.environ.get("CALIBRATE") != "1", reason="set CALIBRATE=1 to run the calibration set")


def _load():
    spec = json.loads((CAL / "expected.json").read_text())
    return spec, load_bank(ROOT / spec["bank"]), load_rubric(ROOT / spec["rubric"])


def _pcm(name: str) -> bytes:
    with wave.open(str(CAL / "clips" / name), "rb") as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, 16000), name
        return w.readframes(w.getnframes())


def _entries():
    if not (CAL / "expected.json").exists():
        return []
    spec, _, _ = _load()
    return [pytest.param(e, id=e["file"]) for e in spec["clips"]]


@pytest.fixture(scope="module")
def ctx():
    os.environ["LM_FAKE"] = "0"
    get_settings.cache_clear()
    spec, bank, rubric = _load()
    yield bank, rubric
    get_settings.cache_clear()


def test_set_has_at_least_ten_clips():
    spec, bank, _ = _load()
    assert len(spec["clips"]) >= 10
    ids = {q.id for q in bank.questions}
    for e in spec["clips"]:
        assert e["question_id"] in ids, e
        assert (CAL / "clips" / e["file"]).exists(), e["file"]


@pytest.mark.parametrize("entry", _entries())
async def test_grade_within_expected_range(ctx, entry):
    bank, rubric = ctx
    question = next(q for q in bank.questions if q.id == entry["question_id"])
    out = await run_grade(question, question.text, [], rubric, [_pcm(entry["file"])])
    scores = {c.id: c.score for c in out.criteria}
    failures = []
    for cid, (lo, hi) in entry["ranges"].items():
        if not lo <= scores[cid] <= hi:
            failures.append(f"{cid}={scores[cid]} not in [{lo},{hi}]")
    for kp in entry.get("covered_includes", []):
        if kp not in out.covered_points:
            failures.append(f"covered_points missing {kp!r}")
    print(f"\n{entry['file']}: {scores} transcript={out.transcript[:80]!r}")
    assert not failures, f"{entry['file']}: " + "; ".join(failures)


@pytest.mark.parametrize("entry", [p for p in _entries() if "relevant" in p.values[0]])
async def test_check_relevance_matches(ctx, entry):
    bank, _ = ctx
    question = next(q for q in bank.questions if q.id == entry["question_id"])
    out = await run_check(question, question.text, [], _pcm(entry["file"]))
    assert out.relevant is entry["relevant"], f"{entry['file']}: reason={out.reason!r}"
```

Also add to `backend/tests/test_calibration_spec.py` (always runs, no model) so `make test` keeps the spec well-formed:

```python
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPEC = ROOT / "calibration" / "expected.json"


@pytest.mark.skipif(not SPEC.exists(), reason="calibration set not created yet")
def test_expected_json_is_well_formed():
    spec = json.loads(SPEC.read_text())
    assert len(spec["clips"]) >= 10
    for e in spec["clips"]:
        assert (ROOT / "calibration" / "clips" / e["file"]).exists()
        for cid, (lo, hi) in e["ranges"].items():
            assert 1 <= lo <= hi <= 5, (e["file"], cid)
```

## Acceptance Criteria

- [ ] ≥10 clips in `calibration/clips/`, each with scripts and expected ranges
- [ ] `make calibrate` re-grades every clip at temperature 0 against the real model and fails on any out-of-range score
- [ ] Calibration never runs under `make test` (gated by `CALIBRATE=1`); the spec-shape test does
- [ ] README explains when and how to run it and how to add a clip
- [ ] Initial run passes and its scores are pasted into `QA_REPORT.md`
- [ ] All tests passing (`make test`)
- [ ] No type errors (`cd backend && mypy app` or `ruff check`)
