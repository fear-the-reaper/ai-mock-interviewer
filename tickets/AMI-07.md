Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md

# AMI-07: `python -m app.lm.cli run` clips-to-report CLI (3 pts, blocked by: AMI-05, AMI-06)

**Agent:** backend-developer · **Wave:** 5 · **Risk:** Low

## Summary

A text-only interview runner that needs no audio hardware and no Live session. It loads a bank and rubric, drives the shared `Brain` with recorded answer clips (16 kHz WAV) in bank order, applies the decision table, lets grading run in the background, runs the final analysis and prints the report JSON. This is `make cli` in the Definition of Done and the engine behind `make calibrate` (AMI-20).

## Implementation Steps

1. **Clip naming convention** (document in README under "CLI"):
   - `clips/<question_id>.wav` is the answer to that question.
   - `clips/<question_id>-2.wav`, `-3.wav` … are answers to that question's follow-up / clarification rounds, used in order. If the Brain asks a follow-up and no further clip exists, the CLI feeds a 0.5 s zero-PCM clip (not an empty buffer, which the Brain treats as "no words" and would loop forever), so Check hears silence and the question closes.
   - Questions with no clip at all get the same 0.5 s silent clip (expected to close as `no_answer`).
   - All clips: WAV, 16 kHz, mono, 16-bit. Other formats are rejected with a clear error.

2. **`backend/app/lm/cli.py`**
   ```python
   from __future__ import annotations

   import argparse
   import asyncio
   import io
   import json
   import logging
   import sys
   import time
   import wave
   from pathlib import Path

   from app.brain import Brain, State
   from app.models import load_bank, load_rubric

   SILENCE = b"\x00" * (16000 * 2 // 2)  # 0.5 s


   def read_wav_16k(path: Path) -> bytes:
       with wave.open(str(path), "rb") as w:
           if (w.getnchannels(), w.getsampwidth(), w.getframerate()) != (1, 2, 16000):
               raise SystemExit(f"{path}: need mono 16-bit 16 kHz WAV, got "
                                f"{w.getnchannels()}ch {w.getsampwidth() * 8}bit {w.getframerate()}Hz")
           return w.readframes(w.getnframes())


   def clips_for(clips_dir: Path, question_id: str) -> list[bytes]:
       files = sorted(clips_dir.glob(f"{question_id}.wav")) + sorted(
           clips_dir.glob(f"{question_id}-*.wav"),
           key=lambda p: int(p.stem.rsplit("-", 1)[1]) if p.stem.rsplit("-", 1)[1].isdigit() else 0,
       )
       return [read_wav_16k(p) for p in files]


   async def run_interview(bank_path: Path, rubric_path: Path, clips_dir: Path, interview_id: str = "cli") -> dict:
       bank, rubric = load_bank(bank_path), load_rubric(rubric_path)
       brain = Brain(bank, rubric)
       log = logging.getLogger("cli")
       transcript: list[dict] = []

       line = await brain.next_line(b"")
       transcript.append({"interviewer": line.say})
       brain.record_asked_text(line.say)

       clip_iters = {q.id: iter(clips_for(clips_dir, q.id)) for q in bank.questions}
       while brain.state == State.SESSION:
           q = brain.questions[-1]
           pcm = next(clip_iters[q.question.id], SILENCE)
           t0 = time.perf_counter()
           line = await brain.next_line(pcm)
           dt = time.perf_counter() - t0
           log.info("q=%s check||flow=%.2fs -> %r", q.question.id, dt, line.say[:60])
           transcript.append({"clip_seconds": len(pcm) / 32000, "interviewer": line.say, "check_flow_s": round(dt, 2)})
           brain.record_asked_text(line.say)
           if line.end:
               break
       report = await brain.finish(interview_id)
       return {"report": report.model_dump(mode="json"), "transcript": transcript}


   def main(argv: list[str] | None = None) -> int:
       p = argparse.ArgumentParser(prog="python -m app.lm.cli")
       sub = p.add_subparsers(dest="cmd", required=True)
       r = sub.add_parser("run", help="run a text-only interview from recorded clips")
       r.add_argument("--bank", required=True, type=Path)
       r.add_argument("--rubric", required=True, type=Path)
       r.add_argument("--clips", required=True, type=Path)
       r.add_argument("--out", type=Path, default=None, help="write report JSON here as well as stdout")
       r.add_argument("-v", "--verbose", action="store_true")
       a = p.parse_args(argv)
       logging.basicConfig(level=logging.INFO if a.verbose else logging.WARNING, stream=sys.stderr)
       if not a.clips.is_dir():
           p.error(f"--clips {a.clips} is not a directory")
       result = asyncio.run(run_interview(a.bank, a.rubric, a.clips))
       text = json.dumps(result, indent=2)
       if a.out:
           a.out.write_text(text)
       print(text)
       return 0


   if __name__ == "__main__":
       raise SystemExit(main())
   ```
   Logs go to stderr so stdout is pure JSON (calibration parses it).

3. **Per-turn log line** records the Check ∥ Flow duration, which is one of the two timings the document says to log from day one (the other, Live's tool-decision time, belongs to AMI-09).

4. **`make cli`** already points at `samples/` and `clips/`; add `backend/clips/.gitkeep` and a README note that `clips/` is git-ignored and users record their own, or use `calibration/clips/` from AMI-20.

## Files to Modify

| File | Action | Description |
|------|--------|-------------|
| `backend/app/lm/cli.py` | Modify | argparse CLI, WAV loading, `run_interview` |
| `backend/clips/.gitkeep` | Create | Default clips directory |
| `backend/tests/test_cli.py` | Create | Tests below |
| `README.md` | Modify | CLI usage and clip naming |

## Tests

### File: `backend/tests/test_cli.py`

```python
import io
import json
import wave
from pathlib import Path

import pytest

from app.lm import cli
from app.models import AnalysisOutput, CheckOutput, CriterionScore, FlowOutput, GradeOutput
from tests.fakes import lm as fake

SAMPLES = Path(__file__).resolve().parents[1] / "samples"


def write_wav(path: Path, seconds: float = 1.0, rate: int = 16000, channels: int = 1):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x00\x01" * int(rate * seconds) * channels)


@pytest.fixture(autouse=True)
def _reset():
    fake.reset()
    yield
    fake.reset()


def test_read_wav_rejects_wrong_format(tmp_path):
    bad = tmp_path / "x.wav"
    write_wav(bad, rate=44100)
    with pytest.raises(SystemExit, match="16 kHz"):
        cli.read_wav_16k(bad)


def test_clips_for_orders_followup_clips(tmp_path):
    for name in ("rate-limiter-10.wav", "rate-limiter.wav", "rate-limiter-2.wav", "other.wav"):
        write_wav(tmp_path / name, seconds=0.1)
    clips = cli.clips_for(tmp_path, "rate-limiter")
    assert len(clips) == 3
    assert cli.clips_for(tmp_path, "missing") == []


async def test_run_interview_feeds_clips_and_silence(tmp_path):
    write_wav(tmp_path / "rate-limiter.wav")
    write_wav(tmp_path / "rate-limiter-2.wav")  # answer to a follow-up
    # q1: follow_up then move_on; q2..q5 have no clips -> silence -> move_on
    fake.push(CheckOutput(reason="r", relevant=True, action="follow_up", say="Which algorithm?"))
    fake.push(CheckOutput(reason="r", relevant=True, action="move_on", say=""))
    fake.push(AnalysisOutput(summary="ok"))
    result = await cli.run_interview(SAMPLES / "bank.json", SAMPLES / "rubric.json", tmp_path)
    report = result["report"]
    assert len(report["questions"]) == 5
    assert report["questions"][0]["status"] == "graded"
    assert report["questions"][0]["followups"] == ["Which algorithm?"]
    assert result["transcript"][0]["interviewer"].startswith("Hi, I'll be your interviewer")
    assert result["transcript"][-1]["interviewer"].endswith("I'll put your feedback together now.")
    assert report["analysis"]["summary"] == "ok"
    assert report["overall_score"] is not None


def test_main_prints_json_and_writes_out(tmp_path, capsys):
    write_wav(tmp_path / "rate-limiter.wav")
    out = tmp_path / "report.json"
    code = cli.main(["run", "--bank", str(SAMPLES / "bank.json"), "--rubric", str(SAMPLES / "rubric.json"),
                     "--clips", str(tmp_path), "--out", str(out)])
    assert code == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed == json.loads(out.read_text())
    assert "report" in printed and "transcript" in printed


def test_main_rejects_missing_clips_dir(tmp_path):
    with pytest.raises(SystemExit):
        cli.main(["run", "--bank", str(SAMPLES / "bank.json"), "--rubric", str(SAMPLES / "rubric.json"),
                  "--clips", str(tmp_path / "nope")])
```

## Logging

The CLI calls `setup_logging()` first, so the actor lines stream to stderr while it runs. At the end, before the report JSON on stdout, print a timing table to stderr:

```text
step            question        ms
check           rate-limiter    812
flow            rate-limiter    905
grade           rate-limiter   2310
...
analyze         -              1540
total wall      -             14022
```

`--log-level DEBUG` forwards to `setup_logging`. `--json-only` suppresses the table.

## Acceptance Criteria

- [ ] `python -m app.lm.cli run --bank samples/bank.json --rubric samples/rubric.json --clips clips/` prints report JSON to stdout with logs on stderr
- [ ] Runs with no microphone, speakers, or Live session; only Gemini Flash calls (or none with `LM_FAKE=1`)
- [ ] Clip naming convention implemented and documented; wrong WAV formats rejected with a clear message
- [ ] Missing clips feed silence so the interview always reaches the closing line
- [ ] Check ∥ Flow duration logged per turn
- [ ] `make cli` works
- [ ] All tests passing (`make test`)
- [ ] No type errors (`cd backend && mypy app` or `ruff check`)
- [ ] `make cli` streams per-actor logs and ends with a timing table plus the report JSON
