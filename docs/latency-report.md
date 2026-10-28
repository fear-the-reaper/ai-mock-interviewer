# Latency report (AMI-24)

2026-10-23. Inputs: the per-interview logs and summaries in `backend/logs/interviews/` (`make latency-report`), plus real-call benchmarks against Vertex AI with the product's actual Check and Flow prompts and schemas. Benchmarks used one synthesized ~18 s spoken answer and its transcript, N = 3–4 per cell, location `global`.

## 1. What the candidate waits for

The silence after an answer is: Live's end-of-speech silence (`VAD_SILENCE_MS`, 2 s) → Live calls `next_line` → the Brain's decision → Live starts speaking.

Real interviews (from the logs):

| Stage | Audio path, 3.6 Flash (dev-eb2f856e, 10 decisions) | Transcript-first, 3.6 Flash (dev-8102d8eb, 3 decisions) |
|---|---|---|
| End of speech → `next_line` | 0.2 s median | under 0.02 s |
| Brain decision (Check ∥ Flow) | 7.8 s median, 11.8 s p90 | 6.2 s median (3.8 / 6.2 / 9.1) |
| Tool response → first audio | 0.64 s median, 0.99 s max | 0.6 s |
| Decision deadline hits | 1 of 10 | 0 |

Live is not the problem. Everything except the decision is under a second. After AMI-25 the decision is a single text-only Check call, because Flow is precomputed while the candidate talks.

Off the critical path: grading 11–15 s per question, final analysis 12.6 s. These set how long the report page takes after the closing line, not the conversation's pace.

## 2. Benchmarks

### Check and Flow on audio (the pre-AMI-25 shape)

| Cell | Check p50 / p90 | Flow p50 / p90 | Thought tokens | Note |
|---|---|---|---|---|
| Baseline, 3.6 Flash | 5.5 / 6.1 s | 5.1 / 5.4 s | 173 / 270 | product config, ≈28 s audio |
| Thinking budget 0 | 3.6 / 4.9 s | 3.4 / 3.7 s | 0 | |
| Thinking level minimal | 3.3 / 3.7 s | 3.3 / 3.7 s | 0 | |
| Thinking level low | 3.8 / 4.0 s | 3.9 / 4.3 s | 42 / 93 | |
| Speech only, no silence pad | 6.5 / 7.2 s | 7.3 / 8.2 s | | shorter audio was not faster |
| Energy-trimmed buffer | 6.3 / 6.7 s | 6.2 / 7.2 s | | no gain |
| **Transcript instead of audio** | **2.6 / 4.3 s** | **2.6 / 3.4 s** | 244 / 219 | became AMI-25 |
| Streaming | 6.3 / 6.8 s, TTFB 5.8 s | 6.6 / 6.8 s, TTFB 6.4 s | | first byte ≈ total |
| Dict JSON schema | 5.7 / 6.4 s | 6.0 / 6.5 s | | no gain over Pydantic |
| New client per call | 8.4 / 10.6 s | 7.0 / 9.3 s | | +2.9 s vs a reused client |
| 3.5 Flash | 5.6 / 7.7 s | 5.3 / 6.0 s | | same as 3.6 |
| 3.5 Flash, minimal thinking | 3.0 / 5.0 s | 3.0 / 3.1 s | 0 | |
| 3.7 Flash | 9.7 / 59.2 s | 30.6 / 54.3 s | | unusable variance |
| `max_output_tokens` 120 | failed 4/4 | failed 4/4 | | JSON truncated |
| Text + minimal thinking | 1.9 / 1.9 s | 2.0 / 2.4 s | 0 | |

### Check on the transcript (the current live path)

| Cell | p50 | p90 | Thought tokens | Decisions (4 runs) |
|---|---|---|---|---|
| 3.6 Flash, default thinking | 2.6 s | 3.1 s | 296 | move_on ×4 |
| **3.6 Flash, thinking budget 0** | **1.38 s** | **1.79 s** | 0 | move_on ×4 |
| 3.6 Flash, thinking level minimal | 1.49 s | 1.68 s | 0 | clarify ×1, move_on ×3 |
| 3.6 Flash, minimal + token cap | 1.56 s | 2.74 s | 0 | move_on ×4 |
| Streaming | 2.5 s, TTFB 2.2 s | 2.8 s | 216 | move_on ×4 |
| Dict JSON schema | 2.8 s | 3.1 s | 266 | move_on ×4 |
| New client per call | 3.5 s | 3.9 s | 213 | move_on ×4 |
| 3.5 Flash | 7.9 s (N=1) | | 350 | 3 of 4 hit 429 quota errors |
| 3.7 Flash | 11.2 s | 45.9 s | 168 | move_on ×4 |
| `max_output_tokens` 120 | failed 4/4 | | | JSON truncated |

## 3. Findings

1. **Thinking is the biggest remaining lever.** On the transcript, Check drops from 2.6 s to 1.38 s at the median with a thinking budget of 0, and its decisions stayed the same in all four runs. Minimal thinking was as fast but flipped one decision to `clarify`.
2. **Production is slower than the bench on the same prompt, and we cannot yet say why.** Text-only Check took 3.8, 6.2 and 9.1 s in the real interview versus 2.6 s p50 in isolation. The log shows no other model call in flight during any of those three, so it is not contention between Check, Flow and grading. The likely causes are thought-token variance and endpoint load, but `lm/client.py` does not log token usage or time to first byte, so this needs instrumentation before it can be confirmed.
3. **3.7 Flash is unusable for the live path.** Its p90 was 46 to 59 s and it rejects minimal thinking. 3.5 and 3.6 perform the same; 3.5 hit quota errors during the run.
4. **Audio and transcript gave different decisions on the same answer.** Audio Check chose `follow_up` in every run; transcript Check chose `move_on` in every run. The transcript loses delivery cues such as hesitation. This needs a decision-level calibration, not just a latency one.
5. **No gain, do not pursue:** streaming (first byte arrives almost at the end because thinking comes first), dict schemas, trimming silence from audio, and `max_output_tokens` caps, which break JSON output at 120 tokens.
6. **Client reuse matters.** A new client per call costs 0.9 s on text and 2.9 s on audio. The product already shares one client and warms it at startup; keep it that way.
7. **After the decision, Live's own end-of-speech silence becomes the largest single wait.** With Check at about 1.4 s, the candidate hears roughly 2 s of VAD silence plus 1.4 s of decision plus 0.6 s before speech starts.

## 4. Recommendations, ranked

| # | Change | Expected saving | Risk | Exact change |
|---|---|---|---|---|
| 1 | Thinking budget 0 for Check and Flow | Check 2.6 → 1.4 s p50, 3.1 → 1.8 s p90 (bench) | Check's judgement may get shallower; one decision flip seen with minimal thinking, none with budget 0 | New setting `LIVE_THINKING_BUDGET=0` passed as `thinking_config={"thinking_budget": 0}` in `GenerateContentConfig` for Check and Flow only; grading and analysis keep the model default |
| 2 | Log token usage and time to first byte on every model call | none directly; explains the 2.6 s vs 6.2 s gap | none | In `lm/client.py`, log `usage_metadata` (prompt, thought, output tokens) on the `ok` line and add them to `Timings` |
| 3 | Pin the live-path model; never use 3.7 Flash | avoids 45–60 s outliers | none | Keep `LM_MODEL=gemini-3.6-flash`, `LM_LOCATION=global`; record 3.7 as excluded in `DECISIONS.md` |
| 4 | Calibrate Check decisions in transcript mode | quality, not time | catches the audio/transcript disagreement | Run the calibration set's gated Check tests with `CHECK_INPUT=text` and with budget 0; widen or fix ranges per clip |
| 5 | Lower `VAD_SILENCE_MS` from 2000 to 1500 | 0.5 s of perceived silence | candidates cut off during thinking pauses | Setting change; A/B on two real interviews and count interruptions and `[silent 60s]` nudges |

Not measured, worth a follow-up: a lower thinking budget for the final analysis to shorten the wait for the report page (12.6 s today).

## 5. The "Live proposes, Brain approves" design

Live would fill `next_line` arguments with its own judgement and proposed line, the Brain would validate them with deterministic rules, and Flash Check would run only as a fallback. Expected saving: the whole Check call, about 1.4 s after recommendation 1. Costs: the spec's rule that the Brain writes every word, key-point leakage if Live sees them, prompt-injection exposure, and decisions that cannot be re-run at temperature 0. With recommendation 1 in place the remaining gain is small compared with those costs. Revisit only if recommendations 1 and 5 do not reach the target.

## 6. Target

Brain decision at or under 2 s p50 and 3 s p90. The bench with recommendation 1 meets it at 1.38 s and 1.79 s. Production must be re-measured after recommendations 1 and 2, because of the unexplained gap in finding 2.

## Reproduce

- Baseline from your own sessions: `make latency-report`.
- Benchmark scripts are throwaway and live outside the repo; every cell above lists its model and configuration so it can be rerun with `google-genai` and the prompts in `backend/app/lm/prompts/`.
