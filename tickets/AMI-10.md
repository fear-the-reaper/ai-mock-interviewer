Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md

# AMI-10: `scripts/mic_client.py` — local microphone/speaker client for the Live bridge (2 pts, blocked by: AMI-09)

**Agent:** backend-developer · **Wave:** 5 · **Risk:** Low

## Summary

A terminal client that drives `LiveBridge` with the machine's microphone and speakers so the bridge can be tuned (VAD, off-script rate, fidelity, pause length) before the frontend exists. `next_line` is answered by a **stub** that walks the sample bank in order: greeting + Q1, then Q2…Qn, then the closing with `end: true`. No Check/Flow, no grading, no Supabase. After each turn it prints the bridge's metrics line.

Run: `cd backend && python -m scripts.mic_client --bank samples/bank.json` (needs `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION`, `LIVE_MODEL` in env; `sounddevice` + PortAudio installed; headphones recommended).

## Implementation Steps

1. **Add the optional dependency** — `backend/pyproject.toml`: `[project.optional-dependencies] mic = ["sounddevice>=0.4", "numpy>=1.26"]`. Document `sudo apt install libportaudio2` in README.

2. **Audio helpers** — `backend/scripts/audio_io.py` (pure, unit-tested)

   ```python
   from __future__ import annotations

   import threading

   import numpy as np


   def float_to_pcm16(samples: np.ndarray) -> bytes:
       """float32 [-1, 1] → little-endian int16 bytes."""
       clipped = np.clip(samples, -1.0, 1.0)
       return (clipped * 32767.0).astype("<i2").tobytes()


   def pcm16_to_float(data: bytes) -> np.ndarray:
       return np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0


   class PlaybackBuffer:
       """Thread-safe FIFO of 24 kHz PCM. `read(n)` zero-fills so the output stream never underruns;
       `flush()` is the `interrupted` handler."""

       def __init__(self) -> None:
           self._buf = bytearray()
           self._lock = threading.Lock()

       def append(self, data: bytes) -> None:
           with self._lock:
               self._buf.extend(data)

       def flush(self) -> int:
           with self._lock:
               n = len(self._buf)
               self._buf.clear()
               return n

       def read(self, nbytes: int) -> bytes:
           with self._lock:
               chunk = bytes(self._buf[:nbytes])
               del self._buf[:nbytes]
           return chunk + b"\x00" * (nbytes - len(chunk))

       def __len__(self) -> int:
           with self._lock:
               return len(self._buf)
   ```

3. **Stub `next_line`** — `backend/scripts/stub_brain.py`

   ```python
   from __future__ import annotations

   from dataclasses import dataclass

   from app.models import QuestionBank


   @dataclass
   class StubLine:
       say: str
       end: bool = False


   class StubBrain:
       """Walks the bank in order. Ignores the answer entirely."""

       def __init__(self, bank: QuestionBank) -> None:
           self.bank = bank
           self.i = -1                       # -1 = greeting not yet given

       @property
       def position(self) -> int:
           return max(1, min(self.i + 1, len(self.bank.questions)))

       @property
       def total(self) -> int:
           return len(self.bank.questions)

       def next_line(self, *, nudge: bool = False) -> StubLine:
           if nudge:
               return StubLine("Take your time. Are you still there?")
           qs = self.bank.questions
           self.i += 1
           if self.i == 0:
               return StubLine(f"{self.bank.greeting} {qs[0].text}")
           if self.i < len(qs):
               return StubLine(f"Thanks. {qs[self.i].text}")
           return StubLine(self.bank.closing, end=True)
   ```

4. **The client** — `backend/scripts/mic_client.py`

   ```python
   from __future__ import annotations

   import argparse
   import asyncio
   import json
   import logging
   import sys
   from pathlib import Path

   import numpy as np
   import sounddevice as sd

   from app.call import Call, InactivityClock, LiveError, PlaybackDone, ToolCall, TurnComplete
   from app.config import get_settings
   from app.live.session import BEGIN_TEXT, LiveBridge
   from app.models import QuestionBank
   from scripts.audio_io import PlaybackBuffer, float_to_pcm16
   from scripts.stub_brain import StubBrain

   IN_RATE, OUT_RATE, BLOCK = 16_000, 24_000, 1600   # 100 ms mic blocks


   async def main(argv: list[str]) -> int:
       ap = argparse.ArgumentParser()
       ap.add_argument("--bank", type=Path, default=Path("samples/bank.json"))
       ap.add_argument("--verbose", action="store_true")
       args = ap.parse_args(argv)
       logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                           format="%(asctime)s %(name)s %(message)s")

       settings = get_settings()
       bank = QuestionBank.model_validate_json(args.bank.read_text())
       call = Call("local", "local", InactivityClock(settings.INACTIVITY_WARN_S, settings.INACTIVITY_CANCEL_S))
       bridge = LiveBridge(call, settings)
       stub = StubBrain(bank)
       loop = asyncio.get_running_loop()
       playback = PlaybackBuffer()
       done = asyncio.Event()

       def on_mic(indata: np.ndarray, frames: int, t, status) -> None:   # PortAudio thread
           loop.call_soon_threadsafe(call.to_live.put_nowait, float_to_pcm16(indata[:, 0]))

       def on_speaker(outdata: np.ndarray, frames: int, t, status) -> None:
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
                       await call.inbox.put(PlaybackDone())
                       print("[playback_done]")
                   continue
               if isinstance(item, bytes):
                   playback.append(item)
                   speaking = True
               elif item.get("event") == "interrupted":
                   n = playback.flush()
                   print(f"[interrupted] flushed {n / 48000:.2f}s")

       async def stub_loop() -> None:
           await bridge.connected.wait()
           await bridge.send_text(BEGIN_TEXT)
           ending = False
           while not done.is_set():
               ev = await call.inbox.get()
               if isinstance(ev, ToolCall):
                   line = stub.next_line(nudge=ev.nudge)
                   call.clear_answer()
                   print(f"[next_line] nudge={ev.nudge} answer_bytes={len(call.peek_answer())} say={line.say!r} end={line.end}")
                   await bridge.send_tool_response(ev.id, line.say, line.end)
                   ending = line.end
               elif isinstance(ev, TurnComplete):
                   print("[turn]", json.dumps(bridge.turn_log[-1]))
               elif isinstance(ev, PlaybackDone) and ending:
                   done.set()
               elif isinstance(ev, LiveError):
                   print("[live error]", ev.exc)
                   done.set()

       with sd.InputStream(samplerate=IN_RATE, channels=1, dtype="float32", blocksize=BLOCK, callback=on_mic), \
            sd.OutputStream(samplerate=OUT_RATE, channels=1, dtype="float32", blocksize=2400, callback=on_speaker):
           bridge_task = asyncio.create_task(bridge.run())
           tasks = [asyncio.create_task(pump_to_speaker()), asyncio.create_task(stub_loop())]
           print("Speak after each question. Ctrl-C to stop.")
           try:
               await done.wait()
           except KeyboardInterrupt:
               pass
           finally:
               await bridge.close()
               for t in tasks + [bridge_task]:
                   t.cancel()
       print("\n=== summary ===")
       print(f"turns={len(bridge.turn_log)} off_script={bridge.off_script_turns}")
       eos = [t["eos_to_tool_ms"] for t in bridge.turn_log if t["eos_to_tool_ms"]]
       fid = [t["fidelity"] for t in bridge.turn_log if t["fidelity"] is not None]
       if eos:
           print(f"eos_to_tool_ms median={sorted(eos)[len(eos)//2]:.0f}")
       if fid:
           print(f"fidelity min={min(fid):.2f} mean={sum(fid)/len(fid):.2f}")
       return 0


   if __name__ == "__main__":
       sys.exit(asyncio.run(main(sys.argv[1:])))
   ```

5. **Makefile** — add `mic: cd backend && python -m scripts.mic_client --bank samples/bank.json`.

6. **Record findings** — after a first session with a real microphone, write the measured off-script rate, median eos→tool ms and fidelity into `DECISIONS.md` under "Live tuning", and adjust `VAD_SILENCE_MS` (1500–2500) if thinking pauses cut answers short.

## Files to Modify

| File | Action | Description |
|------|--------|-------------|
| `backend/pyproject.toml` | Modify | `mic` extra: sounddevice, numpy |
| `backend/scripts/__init__.py` | Create | empty |
| `backend/scripts/audio_io.py` | Create | PCM helpers, `PlaybackBuffer` |
| `backend/scripts/stub_brain.py` | Create | Bank-walking stub |
| `backend/scripts/mic_client.py` | Create | The client |
| `backend/tests/test_audio_io.py` | Create | Helper + stub tests |
| `Makefile` | Modify | `make mic` |
| `README.md` | Modify | PortAudio install note, `make mic` |

## Tests

### File: `backend/tests/test_audio_io.py`

```python
import json
import threading

import numpy as np
import pytest

from app.models import QuestionBank
from scripts.audio_io import PlaybackBuffer, float_to_pcm16, pcm16_to_float
from scripts.stub_brain import StubBrain


def test_float_to_pcm16_roundtrip_and_clip() -> None:
    x = np.array([0.0, 0.5, -0.5, 2.0, -2.0], dtype=np.float32)
    raw = float_to_pcm16(x)
    assert len(raw) == 10
    back = pcm16_to_float(raw)
    assert back[0] == 0.0
    assert back[1] == pytest.approx(0.5, abs=1e-3)
    assert back[3] == pytest.approx(1.0, abs=1e-3)       # clipped
    assert back[4] == pytest.approx(-1.0, abs=1e-3)


def test_playback_buffer_zero_fills_and_flushes() -> None:
    b = PlaybackBuffer()
    b.append(b"\x01\x02\x03")
    assert b.read(2) == b"\x01\x02"
    assert b.read(4) == b"\x03\x00\x00\x00"              # underrun → silence, never raises
    assert len(b) == 0
    b.append(b"\xff" * 100)
    assert b.flush() == 100
    assert b.read(2) == b"\x00\x00"


def test_playback_buffer_is_thread_safe() -> None:
    b = PlaybackBuffer()

    def writer() -> None:
        for _ in range(1000):
            b.append(b"\x01" * 10)

    ts = [threading.Thread(target=writer) for _ in range(4)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert len(b) == 40_000


@pytest.fixture
def bank() -> QuestionBank:
    return QuestionBank.model_validate({
        "title": "T", "greeting": "Hi.", "closing": "Bye.",
        "questions": [{"id": "a", "text": "Q A?", "key_points": ["x"]},
                      {"id": "b", "text": "Q B?", "key_points": ["y"]}],
    })


def test_stub_brain_walks_the_bank(bank: QuestionBank) -> None:
    s = StubBrain(bank)
    assert s.total == 2
    first = s.next_line()
    assert first.say == "Hi. Q A?" and first.end is False and s.position == 1
    second = s.next_line()
    assert second.say == "Thanks. Q B?" and s.position == 2
    last = s.next_line()
    assert last.say == "Bye." and last.end is True


def test_stub_brain_nudge_does_not_advance(bank: QuestionBank) -> None:
    s = StubBrain(bank)
    s.next_line()
    n = s.next_line(nudge=True)
    assert n.say == "Take your time. Are you still there?" and n.end is False
    assert s.next_line().say == "Thanks. Q B?"
```

### Manual checklist (run once with a real microphone; paste results into `DECISIONS.md`)

1. `make mic` connects and says the greeting + Q1 within ~3 s of start.
2. Answer in one or two sentences; after ~2 s of silence the interviewer moves to Q2. `[turn]` line shows `eos_to_tool_ms` and a `fidelity` ≥ 0.8.
3. Pause mid-answer for 1.5 s while thinking: the interviewer must **not** cut in (otherwise raise `VAD_SILENCE_MS`).
4. Start talking while the interviewer is speaking: audio stops at once and `[interrupted]` prints with a flushed amount > 0.
5. Say nothing after a question for 70 s: nothing happens (the stub has no clock); confirm no `off-script` warning appears from Live talking on its own.
6. Finish all questions: closing line plays, `[playback_done]` prints, summary shows `off_script=0` (or the count you got, to be recorded).
7. Stay silent after "Begin." and watch whether Live speaks before calling `next_line`: any such turn appears as `off_script` in the summary.

## Logging

`mic_client.py` calls `setup_logging()` and uses `get_logger("mic")` for device open/close, chunk counts and playback queue depth; the `[brain]`, `[lm]` and `[live]` lines appear interleaved so one terminal shows the whole loop. It runs the real `Brain` (AMI-06) by default; `--stub` keeps the scripted stub for bridge-only tuning.

## Acceptance Criteria

- [ ] `make mic` runs a full bank with the stub, no frontend, no Supabase
- [ ] Mic is captured at 16 kHz mono PCM; playback at 24 kHz; `interrupted` flushes playback
- [ ] Per-turn metrics print after every turn; summary prints off-script count, median eos→tool, fidelity
- [ ] Manual checklist items 1–7 executed and findings written to `DECISIONS.md`
- [ ] All tests passing (`make test`)
- [ ] No type errors (`cd backend && mypy app` or `ruff check`)
- [ ] Default run uses the real Brain so the owner can hold a spoken interview from the terminal
