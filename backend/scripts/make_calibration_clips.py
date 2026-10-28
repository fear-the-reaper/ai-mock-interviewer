"""Synthesize the calibration clips with Gemini TTS → calibration/clips/*.wav (16 kHz mono s16).

Usage: cd backend && .venv/bin/python -m scripts.make_calibration_clips [--only NAME]
Reads the texts from ../calibration/expected.json ("text" per clip). Real model calls; no gcloud.
"""

from __future__ import annotations

import argparse
import json
import sys
import wave
from pathlib import Path

import numpy as np
from google import genai
from google.genai import types

from app.config import get_settings
from app.gcp import shared_credentials

ROOT = Path(__file__).resolve().parents[2]
CAL = ROOT / "calibration"
TTS_MODEL = "gemini-2.5-flash-tts"
STYLE = "Read this aloud naturally, as a candidate answering a question in a job interview: "


def to_16k(pcm24: bytes) -> bytes:
    x = np.frombuffer(pcm24, dtype=np.int16).astype(np.float32)
    n = int(round(len(x) * 16000 / 24000))
    idx = np.linspace(0, len(x) - 1, n)
    y = np.interp(idx, np.arange(len(x)), x)
    return np.clip(y, -32768, 32767).astype(np.int16).tobytes()


def synth(client: genai.Client, text: str, voice: str) -> bytes:
    r = client.models.generate_content(
        model=TTS_MODEL,
        contents=STYLE + text,
        config=types.GenerateContentConfig(
            response_modalities=["AUDIO"],
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice)
                )
            ),
        ),
    )
    cands = r.candidates or []
    content = cands[0].content if cands else None
    parts = (content.parts if content is not None else None) or []
    assert parts, "TTS returned no parts"
    blob = parts[0].inline_data
    assert blob is not None and blob.data is not None, "TTS returned no audio"
    assert "rate=24000" in (blob.mime_type or ""), blob.mime_type
    return to_16k(blob.data)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only")
    args = ap.parse_args()
    spec = json.loads((CAL / "expected.json").read_text())
    s = get_settings()
    if not s.ALLOW_REAL_MODEL_CALLS:
        print("Gemini TTS on Vertex: owner only, set ALLOW_REAL_MODEL_CALLS=1 to run this script")
        return 1
    client = genai.Client(
        vertexai=True,
        project=s.GOOGLE_CLOUD_PROJECT,
        location=s.GOOGLE_CLOUD_LOCATION,
        credentials=shared_credentials(),
    )
    (CAL / "clips").mkdir(parents=True, exist_ok=True)
    total = 0.0
    for e in spec["clips"]:
        if args.only and e["file"] != args.only:
            continue
        pcm = synth(client, e["text"], e.get("voice", "Kore"))
        with wave.open(str(CAL / "clips" / e["file"]), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(pcm)
        secs = len(pcm) / 32000
        total += secs
        print(f"{e['file']:28} {secs:5.1f}s", file=sys.stderr)
    print(f"total {total:.1f}s", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
