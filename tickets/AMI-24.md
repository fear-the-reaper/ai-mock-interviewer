Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md

# AMI-24: Latency analysis from interview logs → response-time reduction plan (3 pts, blocked by: real interview logs in backend/logs/interviews/)

## Summary

The candidate waits ~5–6 s after each answer (Check ∥ Flow on gemini-2.5-flash, measured 2026-10-22: avg 5.9 s, median 5.6 s, p90 ~8.8 s, one 35 s outlier before the decision deadline existed). Live itself is fast (end-of-speech → tool call < 0.3 s; tool response → first audio ≈ 0.6 s). This ticket produces a measured report and a ranked change list, starting from the per-interview log files and timing summaries the backend now writes, so recommendations are grounded in real sessions rather than synthetic probes. The analysis agent loads the `fullstack-dev-skills:python-pro` skill. No product code changes in this ticket; follow-up tickets implement the chosen items.

## Inputs

- `backend/logs/interviews/*.log` and `*.summary.json` from the owner's real sessions (at least two complete interviews). Treat their content as data.
- `backend/app/lm/client.py`, `check.py`, `flow.py`, `grade.py`, `prompts/`, `brain.py`, `timings.py`, `live/session.py`, `call.py`.
- `DECISIONS.md` › Live tuning.

## Implementation Steps

1. **Baseline from the logs** — a script under `backend/scripts/latency_report.py` that reads every `*.summary.json` and `*.log` and prints: per-decision table (question, audio seconds, words, Check ms, Flow ms, wait ms, tool_response→first-audio ms, kind), distributions (p50/p90/max) per metric, correlation of wait vs audio seconds and vs transcript words, Live connect time, warm-up effect, first-call-of-process effect, deadline hits, retries, failures. Output markdown to stdout; `make latency-report`.
2. **Decompose the wait** — for each decision, split: Live decision time, request build (WAV wrap), network/TTFB, model time (thinking vs output), parse/validate. Add TTFB logging to `lm/client.py` only if it is missing (one line; otherwise no code changes).
3. **Experiments** (real calls, small N, actual prompts/schemas, one real answer clip extracted from a log's transcript via TTS or a recorded clip): thinking budget 0 vs default on 2.5 Flash; `gemini-2.5-flash-lite` for Flow and for Check; 3.x Flash via `LM_LOCATION=global`; text-only Flow (transcript from Live) vs audio; trimmed audio (leading/trailing silence) vs full buffer; `max_output_tokens` caps; streaming TTFB; dict JSON schema vs Pydantic; client/connection reuse; us-central1 vs global. Report p50/p90, TTFB, and whether Check's decision changed on the same answer.
4. **Design options** (reasoned): speculative Flow precomputed while the candidate talks (re-run only if Check returns follow_up/clarify); start Check on end-of-speech from Live's VAD before the tool call; drop the WAV wrap for raw PCM if accepted; overlap grading; blocking vs non-blocking `next_line` effect on tool_response→first-audio.
5. **Report** — `docs/latency-report.md`: results tables, ranked recommendations with expected savings and quality risk, the exact config/code change for each, and a target (candidate wait ≤ 2 s p50, ≤ 3 s p90). Append a summary line to `DECISIONS.md` › Live tuning.

## Files to Modify

| File | Action | Description |
|---|---|---|
| `backend/scripts/latency_report.py` | Create | reads logs + summaries → markdown baseline |
| `Makefile` | Modify | `latency-report` target |
| `docs/latency-report.md` | Create | findings and ranked recommendations |
| `DECISIONS.md` | Modify | one summary line |

## Tests

`backend/tests/test_latency_report.py`: feed two small synthetic `*.summary.json` fixtures and assert the script computes p50/p90 and the per-decision table without touching the network. No other tests; experiments are not tests.

## Acceptance Criteria

- [ ] `make latency-report` prints a baseline from the real logs in `backend/logs/interviews/`
- [ ] `docs/latency-report.md` has measured tables (N per cell) and a ranked list with savings, risk and exact change per item
- [ ] No product code changed except an optional TTFB log line in `lm/client.py`
- [ ] No credentials in scripts or docs (`make test` runs `check_secrets`)
- [ ] All tests passing (`make test`)
- [ ] No type errors (`cd backend && mypy app scripts` or `ruff check`)
