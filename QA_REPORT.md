# QA Report — AI Mock Interviewer

Date: 2026-10-23 · QA agent · The repository is not under version control, so there is no commit hash; the state tested is the working tree on this date.

## Sign-off

**Wave 10 (AMI-36 to AMI-41): not signed off yet.** The e2e suite is ported and the new specs are written and type-checked (below). They need migration 0003 applied (the Manager applies it when the wave is complete), the pending backend and frontend pieces, and the owner's run. The sign-offs below cover the builds before Wave 10.


**Staged interviews (AMI-30): QA signs off on the fake LM.** The full e2e suite, 8 specs, ran green with `LM_FAKE=1` against real Gemini Live and real Supabase on 2026-10-23 (table below). There is no open bug: #7, #8 and #11 are fixed and guarded by specs 06a, 06b, 06c and 01. The latest run of the full suite is 9 of 9 green (below).

**Pending real-model checks, waiting on reinstatement and the owner's approval.** On 2026-10-24 Google Cloud Trust & Safety suspended Agent Platform on the project after heavy automated agent traffic, and the owner has appealed. Project rule: no automated real-model runs without the owner's explicit go-ahead. Real-stack e2e (`make e2e`), `make calibrate`, a backend's Live sessions under `LM_FAKE=1`, and the fixture TTS all refuse without `ALLOW_REAL_MODEL_CALLS=1`, which only the owner sets. Once the project is reinstated and the owner approves, run with `ALLOW_REAL_MODEL_CALLS=1`, `LM_FAKE=0` and `E2E_REQUIRE_SPOKEN_FEEDBACK=1`:
- #7: talking over the real spoken feedback (60–90 words) ends COMPLETE with the report.
- #8: a `<no speech>` turn on a real line is re-prompted and the line is then spoken.
- #9: off-topic answers are described as not addressing the question, not as silence.
- #10: "Preparing your feedback…" holds through the real 15–25 s analysis.
- #11: a real question or feedback line interrupted in its first words counts as delivered (spec 06 with real models).
- The spoken-feedback wording and the report's "What your interviewer said" section (spec 04b with `E2E_REQUIRE_SPOKEN_FEEDBACK=1`).

The fake-LM e2e results above were all run before this rule, with real Gemini Live. Repeating them now also needs the owner's approval.

The earlier sign-off stands for the build before AMI-30: every Definition of Done item passed when run for real on 2026-10-23, with bugs 1–4 fixed. Neither sign-off covers AMI-26 (latency changes).

## Definition of Done

| Item | Command | Result | Time | Evidence |
|---|---|---|---|---|
| Unit tests for models, scoring arithmetic, the `next_line` decision table, the output gate, the inactivity clock | `make test` | PASS | 27 s | Secrets scan clean; backend 267 passed, 16 skipped (gated calibration tests); frontend 44 passed in 10 files. Coverage of the five named areas: `test_models.py`, `test_scoring.py`, `test_brain.py` (move_on, follow-up used once, clarify capped at two), `test_live_session.py::test_off_script_turn_audio_dropped_and_reprompted` (audio with no tool call), `test_interview_loop.py::test_nudge_at_warn_and_cancel_at_total` (simulated clock) |
| Text-only interview from clips prints a report | `make cli` | PASS | 35 s | Real `gemini-3.6-flash` via `global`; 11 model calls succeeded; timing table on stderr, report JSON on stdout. Overall 1.0 is expected: the clips in `backend/clips/` are synthetic tones, which Check correctly judges as silence |
| `make dev` starts backend and frontend; a full voice interview works end to end in a browser against real Supabase and Vertex AI | `make dev` commands + Playwright | PASS | boot 12 s; interview 1.7 min | Port 8000 was occupied by the owner's dev-room server, so `make dev`'s two commands were run with the backend on 8003 (frontend on 5173 with `PUBLIC_API_URL`/`PUBLIC_WS_URL` pointed at it): `/health` 200, frontend 200. Full interview with **real** Flash models (`LM_FAKE=0`), real Live and real Supabase, started from the setup page (`E2E_START=ui`): greeting, two answers judged on the transcript (Check 3.0 s and 4.2 s, Flow precomputed), grading, final analysis 12.8 s, report row saved (interview `d3a1c268…`, overall 3.0), report page rendered with score, bars and question cards. The owner's own spoken interviews in the dev room (`dev-51eaf42a`, `dev-eb2f856e`) also completed with reports |
| Playwright suite green, headed, against the running stack | `make e2e` | PASS | 3.5 min | 5 passed, headed Chromium on WSLg (`DISPLAY=:0`), backend on 8003 with the suite's settings (`LM_FAKE=1`, `INACTIVITY_WARN_S=15`, `INACTIVITY_CANCEL_S=30`), real Live and Supabase, workarounds for bugs 1 to 3 removed. Table below |
| Calibration within ranges | `make calibrate` | PASS | 4 min 01 s | 19 passed: 3 spec tests, 13 grading-range tests, 3 Check-decision tests. Real `gemini-3.6-flash`, temperature 0 |
| `README.md` covers setup, env vars and how to run each of the above | review | PASS | – | Root `README.md` rewritten as the entry point: prerequisites, setup including Vertex ADC on WSL and Supabase, both env files (names only), every make target, the e2e backend settings, log locations; links the backend, frontend and e2e guides |
| `DECISIONS.md` lists every open choice and what was picked | review | PASS | – | Reorganised into 8 sections (owner-ordered deviations, transport and Live bridge, Brain and model calls, latency and Live tuning, data and auth, frontend, testing and tooling, environment); duplicates merged, superseded status notes folded into the entries that resolved them, measured numbers kept. Includes the items AMI-21 asked for: End semantics, `next_line` stayed non-blocking, VAD silence 2000 ms, off-script fallback not needed, mic-energy clock reset, `rubric_edits` as a diff list |
| QA has signed off: what was tested, what passed, known low-severity issues | this file | PASS | – | – |

## AMI-57 load test on the e2-micro, 2026-11-01

The harness and the full results are in `tests/load/` (README.md, RESULTS.md). It runs the
production image on the VM with the dev room, aiortc, LiveBridge and the Brain. Only Live's
connect is replaced by a scripted fake, and Flash is faked with `LM_FAKE=1`; no Gemini call
was made.

- **The highest passing N is 1.**
- **N=2 failed after 130 s, on CPU.** The e2-micro used up its burst and was throttled to its
  0.25 vCPU sustained share. Event-loop lag p95 rose from 1.3 ms to 391 ms, 4.6–45% of the
  interviewer's audio frames arrived late, and latency p95 rose from 3.5 s to 8.3 s. There were
  no ICE failures or unexpected closes, and RSS peaked at 160 MB.
- **An interview costs about 0.18 vCPU** in the backend, and about 0.29 vCPU at the VM level
  for one interview. Steal time stayed at most 4% and did not show the throttle. A CPU hog run
  afterwards confirmed it: 30 s at full speed, then 11% of that.
- **Production was down from 22:22:54 to 22:39:30 UTC**, then restored and verified: the
  container is healthy and `/api/rtc/config` returns 401 through Pages.

## AMI-42 redesign: specs realigned, 2026-10-25

The specs follow the redesigned screens:
- **Room:** no counter, stage chip, captions, orb or Done-answering button; specs read the question line (`question`), the interviewer state (`interviewer` `data-state`) and `progress` events.
- **Pre-join:** "Before you start" with "Start interview".
- **Report:** the redesigned sections; no spoken-feedback or summary section.
- **Interviews:** the home page redirects here, and it lists "Recent sessions".
- **Interview page:** it is now the editor.

Spec 13 (Done answering) is deleted, because the owner removed the button. New spec 15 covers tag filters on Interviews and Questions. `npx tsc` is clean, `make test` is green (482 backend, 174 frontend), and the suite lists 22 tests in 14 files.

**Run (model-free subset only, CLAUDE.md rule 8).** 8 of 8 passed in 1.8 min, with a `LM_FAKE=1` backend on 8003 (no `ALLOW_REAL_MODEL_CALLS`) and the frontend on 5174, against real Supabase:
- 07a and 07b.
- 08a.
- 09b.
- 10b.
- 11.
- 15a and 15b.

The backend log shows no Gemini Live connection, 84 model calls all to the fake, and no googleapis.com request. Port 5173 was in use by the owner's server, and the backend allows CORS only from 5173. So this run started Chromium with `--disable-web-security` from a temporary config, since deleted; the owner's run on 5173 needs nothing of the kind. Specs that open a room (01–06, 08b, 09a, 12, 14) and 10a (it sends a real confirmation email) await the owner's run.

## Wave 10 specs (AMI-36 to AMI-41), 2026-10-24: written, awaiting migration 0003 and the owner's run

Type-check and `make test` only. The suite opens Gemini Live, so the owner runs it, and migration 0003 is not applied yet. `npx tsc` is clean, and `npx playwright test --list` finds 21 tests in 14 files. Commands and prerequisites are in `tests/e2e/README.md` › "The owner's run".

**Ported** off `/api/banks` and the old session endpoints:
- **Seeding:** global setup goes through `/api/rubrics`, `/api/questions` and `/api/interviews`.
- **Sessions:** every spec starts a session from the interview page (or `POST /api/sessions` with `E2E_START=api`), then Join on the pre-join screen, and Leaves through its confirmation.
- **No intro stage:** specs wait for the persona-written opening ("Introduction" chip, `say` kind `opening`), which asks question 1 itself.
- **Room hooks:** the interviewer's state is read from the orb's `data-state`; reports are at `/sessions/{id}/report`.
- **Accounts:** `ensure_user.py` writes the Wave 10 profile metadata and a `profiles` row (service key), and gained `--no-profile`.
- **Global setup** creates four accounts: main, nameless, no profile, and fresh.

| Spec | New in Wave 10 |
|---|---|
| 01–06 | ported; 06c now interrupts the line into question 2, since question 1 is asked by the opening |
| 07 | name required on the interview page and `POST /api/sessions` 422 (account with a profile, no name in the token) |
| 08 | starter questions (4), interview and rubric: Starter badge, no Delete, 403 on DELETE/PATCH, a session of the starter interview starts |
| 09a/b | history and pagination over sessions |
| 10a | sign-up, then `/signup/check-email` (skips with the reason if Confirm email is off or the mailer refuses the address; `E2E_SIGNUP_EMAIL`) |
| 10b | sign-up field errors inline |
| 11 | profile gate for an account without a profile, cleared once saved |
| 12 | builder: two questions, an interview with a persona, its page, and a session of it |
| 13 | Done answering? Continue: the answer is judged while the candidate is still talking, so not on silence; `done_answering` logged |
| 14 | second attempt: `/interviews/{id}/progress` and the "Your progress on this interview" section (`progress-section`) on the report |

**Depends on pieces not yet landed** (specs follow docs/wave10-product.md; adapt when they land):
- AMI-38: the persona-written opening, which specs 01, 05 and 13 rely on (`say` kind `opening` with the first name).
- AMI-40: the bridge's `done_answering` (spec 13).
- AMI-36: `profile_required` on `POST /api/sessions`.
- AMI-41: the interview summary. Spec 04b checks "What you talked about" is shown exactly when the report has one; set `E2E_REQUIRE_INTERVIEW_SUMMARY=1` once the backend lands so a missing summary fails. The frontend's progress section (`progress-section`, spec 14) has landed.

## Wave 9 specs (AMI-32 to AMI-35), 2026-10-24: written, awaiting the owner's run

Written and type-checked only (`npx tsc` clean, `make test` green). The suite opens real Gemini Live sessions, and under CLAUDE.md rule 8 agents make no real Gemini or Gemini Live calls, so the owner runs it with the commands in `tests/e2e/README.md` › "The owner's run". Migration 0002 (the shared starters) is already applied to the project.

| Spec | Covers |
|---|---|
| 07a | an account without a name: the name prompt on `/interviews/new`, Start disabled until a name is typed |
| 07b | the same account: `POST /api/interviews` returns 422 `name_required`, and no interview is created |
| 08a | a fresh account: the starter bank and rubric with the "Starter" badge and no Delete, the "Intro + 4 questions" summary, and 403 on DELETE |
| 08b | a fresh account: the starters preselected on `/interviews/new`, the interview starts, and the room shows the intro stage |
| 09a | the practice history shows the newest completed interview with its score, and the link opens its report |
| 09b | "Show older interviews": 21 interviews give a second page, after which the button disappears |

Setup changes: `ensure_user.py create --no-name`. Global setup now creates a nameless account and a fresh named account as well as the main user, and teardown deletes all generated accounts and their session files. The room's 4422 "Your name is required" screen cannot be reached e2e, because a nameless account cannot create an interview; unit tests cover it.

## Interruption guards after the #11 fix, 2026-10-23

Spec 06a was tightened: `ended COMPLETE` must arrive within 10 s of the feedback being interrupted, with no re-delivery and no re-prompt of the feedback line. New spec 06c covers question interruption: the candidate starts talking 1 s into the line for question 1, the line is not repeated, and the speech is judged as question 1's answer. `make test` was green first (363 backend, 57 frontend). Fake LM, real Gemini Live and Supabase, backend on 8003, frontend on 5173, headed Chromium; port 8000 untouched; servers stopped by pid.

| Spec | Result | Time |
|---|---|---|
| 01 intro stage → "Question 1 of 2" | pass | 37.3 s |
| 02 answer advances the counter | pass | 1.2 min |
| 03 silence during the intro → banner → cancelled | pass | 58.5 s |
| 04a End during the intro → ended screen | pass | 9.8 s |
| 04b feedback stage → report (mic looping, preparing notice hard) | pass | 1.9 min |
| 05 greeting uses the first name | pass | 6.9 s |
| 06a talking over the feedback → COMPLETE within 10 s, no re-prompt, report | pass | 1.9 min |
| 06b End after the closing started → COMPLETE, report | pass | 1.7 min |
| 06c question interrupted 1 s in → not repeated, speech judged as the answer | pass | 1.1 min |
| Total | 9 passed | 9.8 min |

Evidence from the per-interview logs:
- **06a:** `turn=10 interrupted after "I couldn't put": the line counts as delivered` at 20:43:09.82, then `FEEDBACK→COMPLETE` at 20:43:10.32. That is 0.5 s; before the fix it took 19 s.
- **06c:** the line for question 1 was interrupted at 20:45:54.04. The candidate's speech was then judged as question 1's answer (`q=1/2 words=55 action=move_on`), with no re-delivery and no re-prompt in that window.

An earlier full run failed 06a on a test bug, not a product bug. The spec counted re-prompts for the whole interview, and in that interview Live had produced `<no speech detected>` twice for the line into question 1, so the loop correctly re-prompted it (#8 working as designed). The feedback interruption itself was correct, at 0.6 s to COMPLETE. The re-prompt check now reads the per-interview log and counts only re-prompts in the window of the line under test.

## Staged interview e2e after the feedback-stage fixes, 2026-10-23

The specs were changed for the fixes to #7–#10:
- 04b no longer mutes the fake mic.
- "Preparing your feedback…" is a hard check again, and 04b asserts that no "listening" state appears between the closing line and the feedback.
- New spec 06 guards #7 with a scriptable mic: 06a talks over the spoken feedback, 06b presses End after the closing line has started.

`make test` was green first (353 backend, 57 frontend). The backend ran with `LM_FAKE=1` and real Gemini Live, confirmed connected before the run. Backend on 8003, frontend on 5173, headed Chromium on WSLg, real Supabase. Port 8000 was untouched and the servers were stopped by pid.

| Spec | Result | Time |
|---|---|---|
| 01 intro stage → "Question 1 of 2" | pass | 49.0 s |
| 02 answer advances the counter | pass | 1.2 min |
| 03 silence during the intro → banner → cancelled | pass | 58.1 s |
| 04a End during the intro → ended screen | pass | 9.4 s |
| 04b feedback stage → report (mic looping, preparing notice hard) | pass | 1.9 min |
| 05 greeting uses the first name | pass | 6.5 s |
| 06a talking over the spoken feedback → COMPLETE, report | pass | 2.1 min |
| 06b End after the closing started → COMPLETE, report | pass | 1.7 min |
| Total | 8 passed | 9.0 min |

Paths confirmed in the per-interview logs:
- **06b:** `session ended (ABORTED) after the analysis: the interview is COMPLETE`, `report saved overall=1.67`, `ended COMPLETE`. On the fake LM the analysis finishes in milliseconds, so the path where the report page polls while the analysis is still running (End during the analysis) is covered by backend unit tests only.
- **06a:** COMPLETE and the report, but by the re-prompt and give-up route: the interrupted feedback was taken for an acknowledgement (#11). The #8 re-prompt machinery was seen working (2 re-prompts, then `continuing as if heard`).

## Staged interview e2e (AMI-30), 2026-10-23

The suite was updated for the intro and feedback stages. The seeded bank has an `intro` block and two graded questions. Every spec waits for the intro stage, spec 04b covers the feedback stage and the report's "What your interviewer said" section, and new spec 05 checks the greeting's first name. The account name now comes from one place: `E2E_FULL_NAME`, default "Avery Quinn", passed from `env.ts` to `ensure_user.py`. The fixed-bug guards (UI start path, no post-sign-in wait, 15/30 s timers) are unchanged. `make test` was green before each run (335 backend, 57 frontend). Backend on 8003, frontend on 5173, headed Chromium on WSLg, real Live and Supabase; port 8000 untouched; servers stopped by pid.

| Spec | Fake LM, run 2 | Fake LM, run 3 | Real models (`LM_FAKE=0`) |
|---|---|---|---|
| 01 intro stage → "Question 1 of 2" | pass 41.6 s | **fail**: stuck "thinking" after the transition (#8) | pass 42.2 s |
| 02 answer advances the counter | pass 1.1 min | pass 1.2 min | not run |
| 03 silence → banner → cancelled (in the intro) | pass 1.1 min | pass 57.7 s | not run |
| 04a End → ended screen | pass 8.9 s | pass 9.9 s | pass 9.3 s |
| 04b feedback stage → report | **fail**: talking over the feedback hangs it (#7) | pass 2.0 min, mic muted after the closing | **fail** ×3, below |
| 05 greeting uses the first name | pass 6.7 s | pass 6.4 s | pass 6.6 s |

Run 2 is the first run of the new specs. After it, 04b mutes the looping fake mic once the closing line is decided, so it checks the listening-candidate path; #7 was open at the time (fixed later the same day; the mute was removed in the run above).

Spec 04b with real models (`E2E_REQUIRE_SPOKEN_FEEDBACK=1`):
1. The closing line came out as `<no speech>` and was never marked as played. `[feedback ready]` was never sent, so the session hung (#8).
2. The closing played, but "Preparing your feedback…" was not shown while the analysis ran (#10). With the check made soft, the next attempt continued.
3. Vertex rejected every Flash call for the project with `403 PERMISSION_DENIED: Request rejected in accordance with our terms of use and policies`, and the same rejection persists for a one-word prompt. The product's fallbacks held: raw question, Check falls back to move_on, questions ungraded, fallback feedback line, interview COMPLETE with a report. Overall was "– / 5" because nothing could be graded. **The "What your interviewer said" section is therefore not yet verified with real models.** It needs the 403 cleared (an owner action in Google Cloud), then a re-run of `E2E_REQUIRE_SPOKEN_FEEDBACK=1 npx playwright test 04-end-and-report.spec.ts -g "completed interview"`.

Verified with real models: the intro check, the profile (7 fields), the transition into question 1, Check on the transcript, the closing with the first name ("That's all my questions, Avery…"), and the greeting ("Hi, Avery, thanks for joining…").

## End-to-end suite (`make e2e`, 2026-10-23, before AMI-30)

Re-run after removing the three workarounds for bugs 1 to 3, so the suite now guards against their regression: interviews start from the setup page by default (`E2E_START=api` is opt-in), the access token is used immediately after sign-in, and the inactivity timers are 15/30 s instead of 35/70 s. Backend on 8003, frontend on 5173, headed Chromium on WSLg, real Live and Supabase, `LM_FAKE=1`.

| Spec | Result | Time |
|---|---|---|
| 01 Start an interview → "Question 1 of 2" after the greeting | pass | 8.4 s |
| 02 A spoken answer from the fake mic advances the counter | pass | 41.6 s |
| 03 Silent mic → inactivity banner → cancellation screen | pass | 1.2 min |
| 04a End button → ended screen (ABORTED) | pass | 9.4 s |
| 04b Completed interview → report with overall score, criterion bars, question cards | pass | 1.3 min |
| Total | 5 passed | 3.5 min |

Regression guards confirmed in the backend and per-interview logs:
- **Bug 1:** zero auth rejections with no wait after sign-in.
- **Bug 2:** all five interviews were created from the setup page (banks and rubrics loaded five times each).
- **Bug 3:** in specs 02 and 04b, mic energy reset the clock 17 and 37 times during answers of 53 and 55 words, and no nudge fired. Spec 03 got its nudge at 15 s and was cancelled.

The timers are bounded by the fixture: one loop of `answer.wav` has 19.25 s of speech and a 13 s silent gap at the loop boundary. `INACTIVITY_WARN_S` must be above 13 s so the answer specs never see a false nudge, and below 19.25 s so a regression of bug 3 nudges mid-answer and fails the suite. The ticket's 5/10 s would cancel spec 04b inside that 13 s gap. Details in `tests/e2e/README.md`.

Earlier run with real Flash models and the UI start path (`E2E_START=ui LM_FAKE=0`): 01 pass in 8.1 s, 04b pass in 1.7 min.

## What was tested

- **Unit and integration (`make test`)**: models and validation, scoring arithmetic, the Brain's decision table and fallbacks, transcript-first Check and speculative Flow, split-answer re-judging, the Live bridge's output gate, approval carry-over, duplicate handling and fidelity, the inactivity clock including mic-energy resets and nudges, WebRTC tracks and signaling, the dev and authenticated WebSockets, REST, auth (JWKS, HS256, leeway), the database layer against a fake Supabase, the migration's RLS shape, per-interview logs and timings, the latency report script; frontend validators, rubric diff, room reducer, socket and peer-connection clients, report view, new-interview page.
- **Real model calls**: the CLI interview, the calibration set, and the real-model e2e run above.
- **Browser flows against the real stack**: the five e2e specs; the setup page start path.
- **Manual sessions by the owner**: spoken interviews in the dev room, whose logs and summaries are in `backend/logs/interviews/` and drove the fixes recorded in `DECISIONS.md`.

## Bugs (`tests/e2e/BUGS.md`)

| # | Bug | Severity | Status |
|---|---|---|---|
| 1 | JWT rejected right after sign-in (clock skew) | medium | fixed 2026-10-23 |
| 2 | Choosing a rubric throws `DataCloneError`; no interview can start from the UI | high | fixed 2026-10-23 |
| 3 | A long answer is nudged mid-sentence and the unspoken nudge swallows the answer | high | fixed 2026-10-23 |
| 4 | A split answer loses the pending line | high | fixed 2026-10-23 (AMI-27) |
| 5 | An acknowledgement turn ending flips the state to listening while the real line is pending | high | fixed 2026-10-23 (AMI-29) |
| 6 | Live's input transcription returns the interviewer's own line as the answer | medium | fixed 2026-10-23 |
| 7 | Talking over the spoken feedback hangs the interview; the computed report is lost | high | fixed 2026-10-23; guarded by spec 06a/06b on the fake LM; real-model re-check pending |
| 8 | A `<no speech>` Live turn leaves the pending line unspoken; in the feedback stage the session hangs | high | fixed 2026-10-23; seen working in spec 06a (re-prompts, then give-up); real-model re-check pending |
| 9 | Spoken feedback says "no spoken responses were recorded" for off-topic answers | low | fixed 2026-10-23; real-model re-check pending |
| 10 | "Preparing your feedback…" not shown while grading and the analysis run | medium | fixed 2026-10-23; hard check in spec 04b on the fake LM; real-model re-check pending |
| 11 | A line interrupted in its first few words is treated as an acknowledgement and re-prompted (feedback: COMPLETE 19 s late) | medium | fixed 2026-10-23; guarded by specs 06a and 06c on the fake LM with real Live |

## Known low-severity issues

- **The wait after an answer is still above target.** 3 to 9 s on `gemini-3.6-flash` in real sessions; the target is 2 s at the median. AMI-26 (thinking budget 0 and related changes) is pending the owner's next test round. Production Check is also slower than the same call in isolation, for reasons not yet known.
- **Echo warning on most interviewer turns.** The mic picks up audio while the interviewer speaks. No false interruptions resulted, so echo cancellation holds, but headphones are recommended.
- **Live occasionally speaks a line too briefly.** Once, 1.7 s of audio for an 11-word line while its transcript covered the whole line. A WARNING marks recurrences; not fixable on our side.
- **Transcript and audio Check can disagree** on follow-up versus move-on for the same answer. AMI-26 adds a transcript-mode calibration.
- **"I don't know" is judged relevant by Check.** Grading still scores it 1 on every criterion, so the outcome matches the spec.
- **Grading and analysis are slow but off the critical path.** One grading call took 31 s; analysis takes about 13 s. They only delay the report page.
- **Model availability drifts.** `gemini-2.5-flash` started returning 404 for this project mid-build; `gemini-3.7-flash` is too slow and variable for the live path.
- **Vertex quota.** Occasional 429 RESOURCE_EXHAUSTED responses, absorbed by the client's retries.
- **`gcloud` hangs on this machine.** The backend no longer depends on it, but `gcloud` CLI commands can stall for 25 s or more.
- **Port clash.** `make dev` and `make dev-room` both use port 8000 and cannot run at the same time.
- **Calibration clips are synthesized speech,** not human recordings.

## Calibration set (AMI-20), anchored 2026-10-23

Model `gemini-3.6-flash` via `global`, prompts grade-v1 / check-v1, clips synthesized with `gemini-2.5-flash-tts`. One temperature-0 grading run per clip; ranges = anchor ±1.

| Clip | Scores (anchor) | Check |
|---|---|---|
| about-you-strong | relevance 5, structure 5, reflection 4, communication 5 | |
| about-you-weak | 2, 2, 2, 2 | |
| challenge-strong | 5, 5, 5, 5 | |
| challenge-vague | 1, 2, 1, 3 | |
| disagreement-strong | 5, 5, 3, 5 | |
| mistake-disguised | 1, 2, 1, 3 | |
| mistake-dont-know | 1, 1, 1, 1 | relevant=True, action=move_on |
| why-this-offtopic | 1, 1, 1, 1 | relevant=False |
| rate-limiter-strong | depth 5, tradeoffs 3, clarity 5 | |
| rate-limiter-dont-know | 1, 1, 1 | relevant=True, action=move_on |
| idempotent-api-partial | 2, 1, 4 | |
| db-index-wrong | 1, 1, 3 | |
| caching-strong | 4, 2, 5 | |

Runs: first `make calibrate` 3 min 07 s, 19 passed; this sign-off run 4 min 01 s, 19 passed. Run-to-run drift at temperature 0 was ±1 on 5 of 46 criterion scores, which is why ranges are anchor ±1 rather than exact.
