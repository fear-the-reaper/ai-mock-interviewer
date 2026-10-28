Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md

# AMI-26: Apply the latency report's top recommendations (3 pts, blocked by: AMI-24, AMI-27, owner's next test round)

## Summary

Implement recommendations 1, 2, 4 and 5 from `docs/latency-report.md` behind settings so the owner can A/B them. Target: Brain decision ≤ 2 s p50, ≤ 3 s p90 in a real interview.

## Implementation Steps

1. **Thinking budget for the live path.** `app/config.py`: `LIVE_THINKING_BUDGET: int | None = 0` (None = model default). `app/lm/client.py`: accept an optional `thinking_budget` per call and pass `thinking_config={"thinking_budget": n}` in `GenerateContentConfig`; Check and Flow pass the setting; grading and analysis pass nothing. Log the budget on the `start` line.
2. **Token usage and time to first byte.** On every `ok` line log `usage_metadata` prompt, thought and output token counts and the request's TTFB if measurable from the SDK; add `thought_tokens` and `prompt_tokens` per decision to `Timings` and averages to the summary JSON and `make latency-report`.
3. **Calibrate Check in transcript mode.** Extend `backend/tests/test_calibration.py` gated Check tests to run with `CHECK_INPUT=text` and `LIVE_THINKING_BUDGET=0` using each clip's text from `calibration/expected.json`; record per-clip action agreement with the audio anchor and fail on `relevant` disagreement.
4. **VAD silence A/B.** No code: document in README that `VAD_SILENCE_MS=1500` is the candidate setting, and add `vad_silence_ms` to the summary JSON so runs can be compared. A shorter silence splits more answers at thinking pauses (BUGS.md #4); compare the re-judge count from AMI-27 between 2000 and 1500 alongside the latency.
5. **Exclude 3.7 Flash.** Startup WARNING if `LM_MODEL` contains `3.7-flash`.

## Acceptance Criteria

- [ ] `LIVE_THINKING_BUDGET=0` logs `thought=0` on Check/Flow lines; grading unaffected
- [ ] Summary JSON and `make latency-report` show thought tokens and TTFB per decision
- [ ] `make calibrate` reports transcript-mode Check agreement; no `relevant` disagreement
- [ ] One real dev-room interview with the new defaults: decision p50 and p90 recorded in DECISIONS.md › Live tuning
- [ ] `make test`, ruff, mypy, secrets check clean
