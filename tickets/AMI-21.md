Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md

# AMI-21: README, DECISIONS.md, QA_REPORT.md, definition-of-done sign-off (2 pts, blocked by: all other tickets)

**Agent:** test-automator (QA) writes QA_REPORT.md; the Manager owns DECISIONS.md and the sign-off; Backend/Frontend supply README sections for their halves. · **Wave:** 10

## Summary

Close the epic: write the README (setup, env vars, make targets, Supabase and Vertex AI setup, how to run each Definition-of-Done item), consolidate every open-choice decision into `DECISIONS.md`, fill in `QA_REPORT.md` from a template that mirrors the Definition of Done line by line, and walk the DoD checklist with real commands. The epic is done only when every `make` target is green and QA has signed off with no open high-severity bug.

## Implementation Steps

1. **README.md** (repo root) with these sections, in order:
   - **What this is**: two paragraphs from the overview's Overview section (Live hears/speaks, the Brain decides; Check ∥ Flow per answer; grading in the background; one final analysis).
   - **Prerequisites**: Python 3.12, Node 20+, a Supabase project, a Google Cloud project with Vertex AI enabled and `gcloud auth application-default login` run, Chromium for Playwright (`npx playwright install chromium`).
   - **Setup**:
     ```bash
     cd backend && python -m venv .venv && . .venv/bin/activate && pip install -e '.[dev]'
     cd ../frontend && npm install && cp .env.example .env   # fill in values
     cd ../tests/e2e && npm install
     cp backend/.env.example backend/.env                     # fill in values
     ```
   - **Supabase project setup**: create the project; run `backend/supabase/migrations/0001_init.sql` in the SQL editor (or `supabase db push`); enable Email auth; copy URL, anon key, service key and JWT secret into the env files.
   - **Vertex AI**: enable the API, set `GOOGLE_CLOUD_PROJECT` / `GOOGLE_CLOUD_LOCATION`, confirm `gemini-3.8-live` and the `LM_MODEL` Flash model are available in that region.
   - **Environment variables** table (backend then frontend then e2e):

     | Variable | Where | Default | Purpose |
     |---|---|---|---|
     | `GOOGLE_CLOUD_PROJECT` | backend | – | Vertex AI project |
     | `GOOGLE_CLOUD_LOCATION` | backend | – | Vertex AI region |
     | `LM_MODEL` | backend | – | Flash model for Check, Flow, grading, analysis |
     | `LIVE_MODEL` | backend | `gemini-3.8-live` | Live session model |
     | `SUPABASE_URL` | backend | – | Supabase REST URL |
     | `SUPABASE_SERVICE_KEY` | backend | – | Service-role key (server only) |
     | `SUPABASE_JWT_SECRET` | backend | – | Verifies user JWTs on REST and WebSocket |
     | `INACTIVITY_WARN_S` | backend | `60` | Nudge after this much silence |
     | `INACTIVITY_CANCEL_S` | backend | `120` | Cancel at this total silence |
     | `VAD_SILENCE_MS` | backend | `2000` | Live VAD silence duration |
     | `LM_TIMEOUT_S` | backend | `30` | Per-call timeout for Check/Flow/analysis |
     | `GRADE_TIMEOUT_S` | backend | `60` | Per-call timeout for grading |
     | `LM_FAKE` | backend | unset | `1` = canned outputs for non-Live model calls (tests) |
     | `PUBLIC_SUPABASE_URL` | frontend | – | Supabase URL |
     | `PUBLIC_SUPABASE_ANON_KEY` | frontend | – | Supabase anon key |
     | `PUBLIC_API_URL` | frontend | `http://localhost:8000` | REST base |
     | `PUBLIC_WS_URL` | frontend | `ws://localhost:8000/ws/call` | WebSocket URL |
     | `E2E_EMAIL`, `E2E_PASSWORD` | e2e | – | QA user |
     | `E2E_BASE_URL`, `E2E_API_URL` | e2e | localhost defaults | Targets |
   - **Make targets** table: `make test` (backend pytest + frontend vitest), `make cli` (`python -m app.lm.cli run --bank samples/bank.json --rubric samples/rubric.json --clips clips/`), `make dev` (backend 8000 + frontend 5173), `make e2e` (Playwright, headed, needs `make dev` running with `INACTIVITY_WARN_S=5 INACTIVITY_CANCEL_S=10`), `make calibrate` (regrades `calibration/` and fails on out-of-range scores), `make mic` (`scripts/mic_client.py` against the Live bridge with local mic/speakers).
   - **Running a voice interview**: sign up at `/login`, upload a bank and rubric (or use `backend/samples/`), start at `/interviews/new`, use headphones.
   - **Logs to watch** (from the overview): per turn, end-of-speech → tool call time, Check ∥ Flow duration, off-script turns, fidelity mismatches.
   - **Project layout**: the tree from IMPLEMENTATION_PLAN.md's Shared Contracts.

2. **DECISIONS.md** — one entry per open choice, format:
   ```markdown
   ## D-001 Raw PCM is wrapped as WAV for generate_content audio parts
   **Context:** Gemini generate_content accepts audio/wav; raw PCM MIME support is not guaranteed.
   **Decision:** `lm/client.py` wraps 16 kHz PCM in a WAV header and sends `audio/wav`.
   **Ticket:** AMI-04
   ```
   Seed with the four pre-recorded decisions from IMPLEMENTATION_PLAN.md (WAV wrapping; `LM_FAKE=1`; WebSocket auth failure closes 4401; REST under `/api`, WebSocket at `/ws/call`), then collect every "DECISIONS.md entry" line other tickets asked for: CSR-only frontend (AMI-02), `?worker&url` vs `new URL` worklet loading if the fallback was needed (AMI-12), `rubric_edits` is the full edited rubric (AMI-17), what "End" does (graceful `COMPLETE` vs `ABORTED` with partial report; AMI-14/AMI-19), the VAD `silence_duration_ms` chosen after tuning (AMI-09), whether `next_line` stayed `NON_BLOCKING` or was switched to blocking (AMI-09), the off-script fallback status (Live voice-only + Silero was or was not needed), raw-mic-energy clock reset if added (AMI-14), and any REST/WS deviation. Grep for `DECISION` across `tickets/`, `backend/`, `frontend/` and `tests/` so nothing is missed.

3. **QA_REPORT.md** template (QA fills it):
   ```markdown
   # QA Report — AI Mock Interviewer
   Date: YYYY-MM-DD · QA agent · Backend/Frontend commit: <hash>

   ## Definition of Done
   | Item | Command | Result | Evidence |
   |---|---|---|---|
   | Unit tests: models, scoring, next_line decision table, output gate, inactivity clock | `make test` | PASS/FAIL | pytest summary line |
   | Text-only interview from clips prints a report | `make cli` | PASS/FAIL | report JSON path |
   | Full voice interview end to end in a browser (real Supabase + Vertex AI) | `make dev` + manual | PASS/FAIL | interview id, report URL |
   | Playwright suite green, headed, against make dev | `make e2e` | PASS/FAIL | `4 passed` |
   | Calibration within ranges | `make calibrate` | PASS/FAIL | summary |
   | README covers setup, env vars, each target | review | PASS/FAIL | – |
   | DECISIONS.md lists every open choice | review | PASS/FAIL | count |

   ## What was tested
   - Browser flows (list each with the spec file)
   - Manual voice sessions (count, bank used, headphones y/n, observed off-script turns, fidelity mismatches, average pause after answer)
   - Calibration results table (clip, expected range, actual)

   ## Open bugs
   | Id | Severity | Summary | Ticket |
   |---|---|---|---|

   ## Known low-severity issues
   - …

   ## Sign-off
   No open high-severity bugs. Signed: QA agent, YYYY-MM-DD
   ```

4. **Definition-of-Done walk** (the Manager runs it, QA records it): execute the checklist in the Tests section below and paste the outputs' summary lines into QA_REPORT.md. Any FAIL goes back to the owning ticket; AMI-21 stays open until all PASS.

5. **Per-turn log review**: from one real voice interview, paste into QA_REPORT.md the five per-turn metrics the overview asks for (tool-decision time, Check ∥ Flow duration, off-script count, fidelity mismatch count, session length) so the first tuning pass has a baseline.

## Files to Modify

| File | Action | Description |
|------|--------|-------------|
| `README.md` | Create | Setup, env vars, make targets, Supabase/Vertex setup, layout |
| `DECISIONS.md` | Create/Modify | Consolidated numbered decisions |
| `QA_REPORT.md` | Create | Filled from the template |
| `backend/.env.example` | Verify | Lists every backend variable in the README table |
| `frontend/.env.example` | Verify | Lists the four `PUBLIC_*` variables |
| `Makefile` | Verify | `test`, `cli`, `dev`, `e2e`, `calibrate`, `mic` all exist and are documented |

## Tests

A shell checklist; every command must exit 0.

```bash
set -e
# 1. Unit tests (backend + frontend)
make test
# 2. Text-only interview from clips
make cli | python3 -c 'import json,sys; r=json.load(sys.stdin); assert "overall_score" in r and r["questions"], r'
# 3. Calibration regression
make calibrate
# 4. Dev servers up (separate terminal): INACTIVITY_WARN_S=5 INACTIVITY_CANCEL_S=10 LM_FAKE=1 make dev
curl -fsS http://localhost:8000/healthz
curl -fsS -o /dev/null http://localhost:5173/
# 5. Browser suite
make e2e
# 6. Type checks and lint on both halves
( cd frontend && npm run check && npm run lint )
( cd backend && ruff check . && mypy app )
# 7. Docs present and non-trivial
test $(wc -l < README.md) -gt 80
grep -c '^## D-' DECISIONS.md | awk '{ if ($1 < 4) exit 1 }'
grep -q 'No open high-severity bugs' QA_REPORT.md
# 8. Manual: one full voice interview against real Supabase + Vertex AI, report page opens; record the interview id in QA_REPORT.md
```

## Acceptance Criteria

- [ ] README covers setup, every env var, every make target, Supabase and Vertex AI setup, and how to run each DoD item
- [ ] DECISIONS.md contains the four pre-recorded decisions plus every decision other tickets flagged, numbered `D-NNN` with context, decision and ticket
- [ ] QA_REPORT.md filled: DoD table all PASS, tested flows, calibration table, per-turn baseline metrics, open bugs (none high), sign-off line
- [ ] `make test`, `make cli`, `make calibrate`, `make e2e` exit 0 on a clean checkout following the README
- [ ] One real voice interview completed end to end with its id recorded
- [ ] All tests passing
- [ ] No TypeScript errors (`npm run check`)
- [ ] Linting passes (`npm run lint`)
