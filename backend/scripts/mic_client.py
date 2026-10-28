"""Terminal client: local microphone and speakers → Live bridge → Brain, no frontend, no Supabase.

    cd backend && python -m scripts.mic_client --bank samples/bank.json --rubric samples/rubric.json

Default runs the real Brain (Check ∥ Flow, grading, final analysis) through the same
InterviewLoop the server uses. `--stub` walks the bank with no model calls, for tuning the
bridge alone (VAD, off-script rate, fidelity, pause length). Needs PortAudio
(`sudo apt install libportaudio2`) and the `mic` extra (`uv pip install -e ".[mic]"`).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np

try:
    import sounddevice as sd
except OSError as e:  # PortAudio missing
    sys.exit(f"{e}\nInstall PortAudio first: sudo apt install libportaudio2")

from app.brain import Brain, InterviewLoop
from app.call import Call, InactivityClock, PlaybackDone
from app.config import get_settings
from app.hooks import LogHooks
from app.interview_log import interview_log
from app.live.session import LiveBridge
from app.lm import client as lm_client
from app.log import get_logger, setup_logging
from app.models import load_bank, load_rubric
from scripts.audio_io import PlaybackBuffer, float_to_pcm16
from scripts.stub_brain import StubBrain

IN_RATE, OUT_RATE, BLOCK = 16_000, 24_000, 1600  # 100 ms mic blocks
OUT_BPS = OUT_RATE * 2
log = get_logger("mic")


class ReportHooks(LogHooks):
    def __init__(self) -> None:
        super().__init__()
        self.report: Any = None

    async def on_report(self, report: Any) -> None:
        await super().on_report(report)
        self.report = report


async def main(argv: list[str]) -> int:
    import time

    with interview_log(f"local-{time.strftime('%H%M%S')}"):
        return await _main(argv)


async def _main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--bank", type=Path, default=None, help="default: DEV_BANK setting")
    ap.add_argument("--rubric", type=Path, default=None, help="default: DEV_RUBRIC setting")
    ap.add_argument("--stub", action="store_true", help="walk the bank with no model calls")
    ap.add_argument("--log-level", default=None, help="INFO (default) or DEBUG")
    ap.add_argument("--out", type=Path, default=None, help="write the report JSON here")
    args = ap.parse_args(argv)
    setup_logging(args.log_level)

    settings = get_settings()
    if args.bank is None:
        args.bank = Path(settings.DEV_BANK)
    if args.rubric is None:
        args.rubric = Path(settings.DEV_RUBRIC)
    bank = load_bank(args.bank)
    call = Call(
        "local", "local", InactivityClock(settings.INACTIVITY_WARN_S, settings.INACTIVITY_CANCEL_S)
    )
    bridge = LiveBridge(call, settings)
    brain: Any = StubBrain(bank) if args.stub else Brain(bank, load_rubric(args.rubric))
    hooks = ReportHooks()
    await lm_client.warm_up()  # credentials + first Flash call, before Live connects
    loop_ = InterviewLoop(call, bridge, brain, hooks=hooks)
    aio = asyncio.get_running_loop()
    playback = PlaybackBuffer()
    mic_chunks = 0
    log.info(
        "mode=%s bank=%s questions=%d live=%s lm=%s",
        "stub" if args.stub else "brain",
        bank.title,
        len(bank.questions),
        settings.LIVE_MODEL,
        settings.LM_MODEL,
    )

    def on_mic(indata: np.ndarray, frames: int, t: Any, status: Any) -> None:  # PortAudio thread
        nonlocal mic_chunks
        mic_chunks += 1
        if status:
            aio.call_soon_threadsafe(log.warning, "mic status %s", status)
        aio.call_soon_threadsafe(call.to_live.put_nowait, float_to_pcm16(indata[:, 0]))

    def on_speaker(outdata: np.ndarray, frames: int, t: Any, status: Any) -> None:
        raw = playback.read(frames * 2)
        outdata[:, 0] = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0

    async def pump_to_speaker() -> None:
        """to_client → playback buffer; synthesises playback_done when the buffer drains."""
        speaking = False
        while True:
            try:
                item = await asyncio.wait_for(call.to_client.get(), 0.1)
            except TimeoutError:
                if speaking and len(playback) == 0:
                    speaking = False
                    log.info("playback drained → playback_done (mic_chunks=%d)", mic_chunks)
                    await call.inbox.put(PlaybackDone())
                continue
            if isinstance(item, bytes):
                playback.append(item)
                speaking = True
                log.debug(
                    "playback +%.2fs queue=%.2fs", len(item) / OUT_BPS, len(playback) / OUT_BPS
                )
            else:
                ev = item.get("event")
                if ev == "interrupted":
                    n = playback.flush()
                    log.info("interrupted: flushed %.2fs of playback", n / OUT_BPS)
                elif ev == "ended":
                    log.info("ended status=%s", item.get("status"))
                else:
                    log.info("event %s", json.dumps(item))

    async def print_turns() -> None:
        seen = 0
        while True:
            await asyncio.sleep(0.2)
            while seen < len(bridge.turn_log):
                print("[turn]", json.dumps(bridge.turn_log[seen]), file=sys.stderr)
                seen += 1

    log.info("opening audio devices: in=%d Hz out=%d Hz", IN_RATE, OUT_RATE)
    with (
        sd.InputStream(
            samplerate=IN_RATE, channels=1, dtype="float32", blocksize=BLOCK, callback=on_mic
        ),
        sd.OutputStream(
            samplerate=OUT_RATE, channels=1, dtype="float32", blocksize=2400, callback=on_speaker
        ),
    ):
        side = [asyncio.create_task(pump_to_speaker()), asyncio.create_task(print_turns())]
        bridge_task = asyncio.create_task(bridge.run())
        loop_task = asyncio.create_task(loop_.run())
        print("Speak after each question. Ctrl-C to stop.", file=sys.stderr)
        status = "ABORTED"
        try:
            status = await loop_task
        except asyncio.CancelledError:
            pass
        finally:
            await bridge.close()
            for t in side + [bridge_task]:
                t.cancel()
    log.info("closed audio devices (mic_chunks=%d)", mic_chunks)

    print("\n=== summary ===", file=sys.stderr)
    print(
        f"status={status} turns={len(bridge.turn_log)} off_script={bridge.off_script_turns}",
        file=sys.stderr,
    )
    eos = [t["eos_to_tool_ms"] for t in bridge.turn_log if t["eos_to_tool_ms"]]
    brain_ms = [t["brain_ms"] for t in bridge.turn_log if t["brain_ms"]]
    fid = [t["fidelity"] for t in bridge.turn_log if t["fidelity"] is not None]
    if eos:
        print(f"eos_to_tool_ms median={sorted(eos)[len(eos) // 2]:.0f}", file=sys.stderr)
    if brain_ms:
        print(f"brain_ms median={sorted(brain_ms)[len(brain_ms) // 2]:.0f}", file=sys.stderr)
    if fid:
        print(f"fidelity min={min(fid):.2f} mean={sum(fid) / len(fid):.2f}", file=sys.stderr)
    if hasattr(brain, "timing_rows"):
        for step, qid, ms in brain.timing_rows():
            print(f"{step:<12}{qid:<20}{ms:>8}", file=sys.stderr)
    print(loop_.timings.format_block(), file=sys.stderr)
    if hooks.report is not None:
        report = hooks.report.model_dump() if hasattr(hooks.report, "model_dump") else hooks.report
        text = json.dumps(report, indent=2)
        if args.out:
            args.out.write_text(text)
            log.info("report written to %s", args.out)
        else:
            print(text)
    return 0 if status == "COMPLETE" else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
