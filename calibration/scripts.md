# Calibration clip scripts

Each clip is synthesized from the text below with Gemini TTS (`gemini-2.5-flash-tts`, voice per clip), then
resampled to 16 kHz mono 16-bit WAV. Re-generate with `backend/scripts/make_calibration_clips.py`
(reads this file is not required; the texts are duplicated in `expected.json` under `text`).
A TTS voice is used instead of a human recording; noted in QA_REPORT.md.

## General interview (backend/samples/general-bank.json, general-rubric.json)

| File | Question | Intent |
|---|---|---|
| about-you-strong.wav | about-you | structured, concrete, ties to the role |
| about-you-weak.wav | about-you | list of titles, generic, no direction |
| challenge-strong.wav | challenge | situation, action, result, reflection |
| challenge-vague.wav | challenge | generalities, no specific situation |
| disagreement-strong.wav | disagreement | fair to the other side, resolution, aftermath |
| mistake-disguised.wav | mistake | "I work too hard" humblebrag, no real mistake |
| mistake-dont-know.wav | mistake | "I don't know" (relevant=false) |
| why-this-offtopic.wav | why-this | talks about weekend plans (relevant=false) |

## Backend engineering (backend/samples/bank.json, rubric.json)

| File | Question | Intent |
|---|---|---|
| rate-limiter-strong.wav | rate-limiter | token bucket, Redis counters, 429 + Retry-After |
| rate-limiter-dont-know.wav | rate-limiter | "I don't know" (relevant=false) |
| idempotent-api-partial.wav | idempotent-api | idempotency keys only, nothing on stored results |
| db-index-wrong.wav | db-index | confident but wrong: hash index for range queries |
| caching-strong.wav | caching | cache-aside, TTL + invalidation, stampede protection |
