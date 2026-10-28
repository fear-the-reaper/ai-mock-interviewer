"""Text-only interview runner: recorded answer clips → Brain → report JSON.

    python -m app.lm.cli run --bank samples/bank.json --rubric samples/rubric.json --clips clips/

Needs no microphone, speakers or Live session. Logs stream to stderr; stdout is pure JSON.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
import wave
from pathlib import Path
from typing import Any

from app.brain import Brain, State
from app.config import get_settings
from app.interview_log import current as current_log
from app.interview_log import interview_log
from app.lm import client
from app.lm.grade import AnswerTiming, TranscriptChunk
from app.log import get_logger, setup_logging
from app.models import load_bank, load_rubric

SILENCE = b"\x00" * (16000 * 2 // 2)  # 0.5 s of 16 kHz 16-bit mono silence
log = get_logger("cli")


def read_wav_16k(path: Path) -> bytes:
    with wave.open(str(path), "rb") as w:
        if (w.getnchannels(), w.getsampwidth(), w.getframerate()) != (1, 2, 16000):
            raise SystemExit(
                f"{path}: need mono 16-bit 16 kHz WAV, got "
                f"{w.getnchannels()}ch {w.getsampwidth() * 8}bit {w.getframerate()}Hz"
            )
        return w.readframes(w.getnframes())


def _round_index(p: Path) -> int:
    tail = p.stem.rsplit("-", 1)[1]
    return int(tail) if tail.isdigit() else 0


def transcripts_for(transcripts_dir: Path | None, question_id: str) -> list[str]:
    """`<question_id>.txt`, `<question_id>-2.txt`, ... in round order (AMI-25, optional)."""
    if transcripts_dir is None or not transcripts_dir.is_dir():
        return []
    files = sorted(transcripts_dir.glob(f"{question_id}.txt")) + sorted(
        transcripts_dir.glob(f"{question_id}-*.txt"), key=_round_index
    )
    return [f.read_text().strip() for f in files]


def clips_for(clips_dir: Path, question_id: str) -> list[bytes]:
    """`<id>.wav` first, then `<id>-2.wav`, `<id>-3.wav`, ... in numeric order."""
    files = sorted(clips_dir.glob(f"{question_id}.wav")) + sorted(
        clips_dir.glob(f"{question_id}-*.wav"), key=_round_index
    )
    return [read_wav_16k(p) for p in files]


async def run_interview(
    bank_path: Path,
    rubric_path: Path,
    clips_dir: Path,
    interview_id: str | None = None,
    transcripts_dir: Path | None = None,
) -> dict[str, Any]:
    interview_id = interview_id or f"cli-{time.strftime('%H%M%S')}"
    with interview_log(interview_id):
        return await _run_interview(
            bank_path, rubric_path, clips_dir, interview_id, transcripts_dir
        )


async def _run_interview(
    bank_path: Path,
    rubric_path: Path,
    clips_dir: Path,
    interview_id: str,
    transcripts_dir: Path | None = None,
) -> dict[str, Any]:
    t_start = time.perf_counter()
    await client.warm_up()  # pay the cold start here, not on the first Check/Flow
    bank, rubric = load_bank(bank_path), load_rubric(rubric_path)
    brain = Brain(bank, rubric)
    transcript: list[dict[str, Any]] = []
    log.info(
        "bank=%r questions=%d rubric=%r clips=%s",
        bank.title,
        len(bank.questions),
        rubric.title,
        clips_dir,
    )

    line = await brain.next_line(b"")
    transcript.append({"interviewer": line.say})
    brain.record_asked_text(line.say)

    clip_iters = {q.id: iter(clips_for(clips_dir, q.id)) for q in bank.questions}
    tx_iters = {q.id: iter(transcripts_for(transcripts_dir, q.id)) for q in bank.questions}
    while brain.state == State.SESSION:
        q = brain.questions[-1]
        pcm = next(clip_iters[q.question.id], None)
        if pcm is None:
            log.info("q=%s no more clips; feeding 0.5s silence", q.question.id)
            pcm = SILENCE
        tx = next(tx_iters[q.question.id], None)
        timing = (
            AnswerTiming(question_asked_at=0.0, chunks=[TranscriptChunk(text=tx, at=0.0)])
            if tx
            else None
        )
        t0 = time.perf_counter()
        line = await brain.next_line(
            pcm, transcript_words=len(tx.split()) if tx else None, timing=timing
        )
        dt = time.perf_counter() - t0
        log.info(
            "step=next_line q=%s clip=%.1fs check||flow=%dms → %r",
            q.question.id,
            len(pcm) / 32000,
            int(dt * 1000),
            line.say,
        )
        transcript.append(
            {
                "clip_seconds": round(len(pcm) / 32000, 2),
                "interviewer": line.say,
                "check_flow_s": round(dt, 3),
            }
        )
        brain.record_asked_text(line.say)
        if line.end:
            break
    report = await brain.finish(interview_id)
    brain.timings.wall_ms = int((time.perf_counter() - t_start) * 1000)
    rows = brain.timings.rows() + [("total wall", "-", brain.timings.wall_ms)]
    summary = {"interview_id": interview_id, "status": "COMPLETE", **brain.timings.summary()}
    log.info("timings interview=%s\n%s", interview_id, brain.timings.format_block())
    if (ilog := current_log()) is not None:
        ilog.write_summary(summary)
        ilog.write_report(report.model_dump(mode="json"))
        log.info("log file %s, summary %s", ilog.path, ilog.summary_path.name)
    return {
        "report": report.model_dump(mode="json"),
        "transcript": transcript,
        "timings": [{"step": s, "question": q, "ms": ms} for s, q, ms in rows],
        "summary": summary,
    }


def format_timing_table(timings: list[dict[str, Any]]) -> str:
    lines = [f"{'step':<15} {'question':<18} {'ms':>7}"]
    lines += [f"{t['step']:<15} {t['question']:<18} {t['ms']:>7}" for t in timings]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m app.lm.cli")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run a text-only interview from recorded clips")
    r.add_argument("--bank", required=True, type=Path)
    r.add_argument("--rubric", required=True, type=Path)
    r.add_argument("--clips", required=True, type=Path, help="dir of <question_id>[-n].wav")
    r.add_argument("--out", type=Path, default=None, help="also write the JSON here")
    r.add_argument("--log-level", default=None, help="DEBUG logs prompts and raw model JSON")
    r.add_argument("--json-only", action="store_true", help="suppress the timing table")
    r.add_argument(
        "--transcripts",
        type=Path,
        default=None,
        help="dir of <question_id>[-n].txt transcripts; enables text-input Check/Flow (AMI-25)",
    )
    r.add_argument("--check-input", choices=["text", "audio"], default=None)
    r.add_argument("--flow-input", choices=["text", "audio"], default=None)
    a = p.parse_args(argv)
    setup_logging(a.log_level)
    if not a.clips.is_dir():
        p.error(f"--clips {a.clips} is not a directory")
    if a.check_input:
        os.environ["CHECK_INPUT"] = a.check_input
    if a.flow_input:
        os.environ["FLOW_INPUT"] = a.flow_input
    if a.check_input or a.flow_input:
        get_settings.cache_clear()
    result = asyncio.run(run_interview(a.bank, a.rubric, a.clips, transcripts_dir=a.transcripts))
    if not a.json_only:
        print("\n" + format_timing_table(result["timings"]) + "\n", file=sys.stderr)
    text = json.dumps(result, indent=2)
    if a.out:
        a.out.write_text(text)
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
