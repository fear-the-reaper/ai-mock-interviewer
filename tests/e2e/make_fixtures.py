"""Build the e2e audio fixtures (run with backend/.venv/bin/python from the repo root).

- fixtures/silence.wav: 5 s of silence (the inactivity spec's fake microphone).
- fixtures/answer.wav: 10 s silence (lets the greeting play), a Gemini-TTS spoken answer,
  then 3 s silence so Live's VAD ends the turn. The 13 s silent gap at the loop boundary and the
  ~19 s of speech bound the e2e backend's INACTIVITY_WARN_S (15 s; see README.md). 48 kHz mono
  16-bit PCM, which Chromium's --use-file-for-fake-audio-capture accepts. Chromium loops the file.
- fixtures/speech.wav: the spoken part of answer.wav only, 16 kHz mono. Spec 06 plays it into the
  mic on cue (the candidate talking over the feedback). `make_fixtures.py speech` rebuilds it from
  answer.wav without any model call.
No credentials are read here beyond the app's own ADC path (app.gcp); nothing is printed.

The Gemini TTS step is a real model call: it runs only with ALLOW_REAL_MODEL_CALLS=1, set by the
owner (project rule, 2026-10-24). `make_fixtures.py speech` makes no model call and needs no flag.
"""

from __future__ import annotations

import os
import sys
import wave
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
RATE = 48000
ANSWER = (
    "Sure. I'm a backend developer with about four years of experience, mostly building "
    "APIs in Python and Go for a payments company. Lately I've led the work on our retry "
    "and idempotency layer, and I'm looking for a role where I can own more of the system "
    "design. Outside work I mentor two junior engineers."
)


def write_speech(threshold: float = 0.01) -> float:
    """fixtures/speech.wav: the non-silent span of answer.wav, resampled to 16 kHz."""
    with wave.open(str(HERE / "fixtures" / "answer.wav"), "rb") as w:
        rate = w.getframerate()
        pcm = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
    x = pcm.astype(np.float32) / 32768
    win = rate // 4
    starts = range(0, len(x) - win, win)
    loud = [i for i in starts if np.sqrt(np.mean(x[i : i + win] ** 2)) > threshold]
    span = pcm[loud[0] : loud[-1] + win]
    out = np.clip(resample(span, rate, 16000), -32768, 32767).astype(np.int16)
    with wave.open(str(HERE / "fixtures" / "speech.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(out.tobytes())
    return len(out) / 16000


def write(path: Path, pcm: bytes) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm)


def resample(x: np.ndarray, src: int, dst: int) -> np.ndarray:
    n = int(round(len(x) * dst / src))
    idx = np.linspace(0, len(x) - 1, n)
    return np.interp(idx, np.arange(len(x)), x.astype(np.float32))


def main() -> int:
    if sys.argv[1:] == ["speech"]:  # rebuild speech.wav from the existing answer.wav, no TTS
        print(f"speech.wav {write_speech():.1f}s")
        return 0
    if os.environ.get("ALLOW_REAL_MODEL_CALLS") != "1":
        msg = "make_fixtures.py: set ALLOW_REAL_MODEL_CALLS=1 (owner only) to run it"
        print(msg, file=sys.stderr)
        return 1
    silence = np.zeros(RATE * 5, dtype=np.int16).tobytes()
    write(HERE / "fixtures" / "silence.wav", silence)

    sys.path.insert(0, str(HERE.parents[1] / "backend"))
    from google import genai
    from google.genai import types

    from app.config import get_settings
    from app.gcp import shared_credentials

    s = get_settings()
    client = genai.Client(
        vertexai=True,
        project=s.GOOGLE_CLOUD_PROJECT,
        location=s.GOOGLE_CLOUD_LOCATION,
        credentials=shared_credentials(),
    )
    r = client.models.generate_content(
        model="gemini-2.5-flash-tts",
        contents=(
            "Read this aloud naturally, as a candidate answering an interview question: " + ANSWER
        ),
        config=types.GenerateContentConfig(
            response_modalities=["AUDIO"],
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name="Kore")
                )
            ),
        ),
    )
    blob = r.candidates[0].content.parts[0].inline_data  # type: ignore[index,union-attr]
    assert blob is not None and blob.data is not None and "rate=24000" in (blob.mime_type or "")
    speech = resample(np.frombuffer(blob.data, dtype=np.int16), 24000, RATE)
    speech = np.clip(speech, -32768, 32767).astype(np.int16)
    lead = np.zeros(RATE * 10, dtype=np.int16)
    tail = np.zeros(RATE * 3, dtype=np.int16)
    pcm = np.concatenate([lead, speech, tail]).tobytes()
    write(HERE / "fixtures" / "answer.wav", pcm)
    speech_s = len(speech) / RATE
    print(f"answer.wav {len(pcm) / 2 / RATE:.1f}s (speech {speech_s:.1f}s), silence.wav 5.0s")
    print(f"speech.wav {write_speech():.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
