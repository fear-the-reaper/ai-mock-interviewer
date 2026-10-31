# e2e bug reports

One section per bug: Steps / Expected / Actual / Logs / Severity (high, medium, low). QA files; the
Manager assigns the fix. Nothing ships with an open high.

## 1. JWT rejected right after sign-in: "The token is not yet valid (iat)" — **fixed 2026-10-23**

- **Status: fixed 2026-10-23 (Backend).** `verify_jwt` passes `leeway=` to both decode paths (JWKS and HS256), from the new setting `JWT_LEEWAY_S` (default 10 s), wired through `routes/deps.py` and `routes/call.py`. Tests: a token with `iat` 5 s in the future is accepted by default and rejected with `leeway=0`; an `exp` 60 s in the past is still rejected. The suite's 3 s post-sign-in wait can be removed.

- **Steps:** sign in with supabase-js (ES256 token), immediately `POST /api/banks` with the Bearer token.
- **Expected:** 201.
- **Actual:** `401 {"detail":"invalid token: The token is not yet valid (iat)"}` when the backend's clock is ~1 s behind Supabase's (measured: local 21:41:47 vs Supabase `Date` 21:41:48). A retry a few seconds later succeeds.
- **Logs:** e2e run 2026-10-23, global-setup `POST /banks: 401`.
- **Where:** `backend/app/auth.py` `jwt.decode(...)` (both JWKS and HS256 paths) passes no `leeway`; PyJWT then requires `iat <= now` exactly. Supabase issues `iat` at its own clock.
- **Severity:** medium. The SPA calls `/api/banks` right after login, so a user with a slightly slow clock gets a one-off 401. Fix: `leeway=30` (seconds) in both decode calls. e2e mitigates with a 3 s wait after sign-in until then.


## 2. `/interviews/new`: choosing a rubric throws `DataCloneError`, Start stays disabled — **fixed 2026-10-23**

- **Steps:** sign in, open `/interviews/new`, pick a bank, pick a rubric.
- **Expected:** the rubric editor renders and Start becomes enabled.
- **Actual:** Vite client log: `DataCloneError: Failed to execute 'structuredClone' on 'Window': #<Object> could not be cloned` at `chooseRubric src/routes/interviews/new/+page.svelte:43`; `edited` stays null, "Start interview" stays disabled. Reproduced headed in Chromium (trace: `test-results/01-start-*/trace.zip`, page snapshot in `error-context.md`).
- **Cause:** `rubrics` is a Svelte 5 `$state` array, so `row.data` is a deep reactive proxy; `structuredClone` cannot clone proxies. Same pattern in `reset()` (`structuredClone(original)`).
- **Fix (frontend):** `structuredClone($state.snapshot(row.data))` (and the same in `reset()`), or `JSON.parse(JSON.stringify(...))`. The vitest component test mocks `api.get` with plain objects outside `$state`, which is why it passed.
- **Severity:** high. No interview can be started from the UI. e2e works around it by creating the interview through `POST /api/interviews` (helpers.ts `startInterview`, `E2E_START=api`, the default until this is fixed); `E2E_START=ui` restores the UI path.
- **Fixed:** `structuredClone($state.snapshot(...))` in `chooseRubric` and `reset()` (frontend/src/routes/interviews/new/+page.svelte); audit found no other clone/postMessage of reactive state. Regression vitest `src/routes/interviews/new/page.test.ts`. Verified: `E2E_START=ui npx playwright test 01-start.spec.ts` passes (8.0 s) against backend 8002 + frontend 5173 with the real Supabase project.

## 3. A nudge Live never spoke swallows the candidate's next answer (re-delivered instead of decided) — **fixed 2026-10-23**

- **Status: fixed 2026-10-23 (Backend).** (a) The bridge computes the RMS of every inbound 16 kHz chunk (both transports: the WebSocket reader and the WebRTC `pump_mic` both feed `call.to_live`, which the bridge's `_pump_mic` drains) and, above `MIC_ENERGY_THRESHOLD` (default 0.01, normalised; the e2e fixture's speech crosses it in all 20 spoken seconds, its silence never), puts a `MicActivity` event on the inbox at most once per second; the loop resets the inactivity clock on it. Suppressed while the interviewer is SAYING (echo) and before "Begin.". (b) In the loop, transcription arriving while a nudge is pending and unspoken drops the nudge, and a `next_line` with transcribed words while the nudge is still pending consults the Brain instead of re-delivering it. Unit tests in `test_live_session.py` and `test_interview_loop.py`. Real Live, `INACTIVITY_WARN_S=10`, 20.5 s spoken answer over WebRTC right after the question (interview `dev-704df1e5`, 2026-10-23 15:53): 19 `MicActivity` clock resets, no `[silent 60s]`, answer judged (`action=follow_up`, Check 4.7 s on the transcript). The suite can return to short timers (e.g. 10/20 s).

- **Steps:** backend with short timers (5/10 s). Greeting ends; candidate is silent 5 s → nudge; the candidate starts speaking just as the nudge response is sent (Live stays silent, barge-in); candidate finishes a 20 s answer.
- **Expected:** the answer is judged (Check/Flow), the counter advances or a follow-up is asked.
- **Actual:** `[brain] next_line while THINKING 20.5s after an unspoken response: re-delivering pending say 'Take your time. Are you still there?'` → the 33 s answer buffer is dropped (`answer buffer reset (dropped 33.0s)`), Live speaks the stale nudge, `decisions=0`, and the next silence cancels the interview. Interview `0c7f82be-e88f-4783-b76f-62cf409c3609`, 2026-10-23 02:58:31–02:59:10 (backend log in the e2e scratch dir; per-interview file under `backend/logs/interviews/`).
- **Cause (two parts):** (a) the inactivity clock resets only on `InputTranscript`, and Live delivers the input transcription once, at the *end* of an utterance, so a candidate who talks for longer than `INACTIVITY_WARN_S` looks silent the whole time and is nudged mid-answer (the architecture document anticipated this: "If testing shows candidates being nudged while they're talking, also reset the clock on raw mic energy above a threshold"). Reproduced 7 times in a row in interview `f84d38ba-b067-43b4-aa1c-a25796a4c5b6` (2026-10-23 03:09–03:13, 20 s timers, 19.5 s spoken answer): `silent 20s: nudging` → `heard user: …` 9 s later → `next_line while THINKING 9.1s after an unspoken response: re-delivering pending say 'Take your time…'`. (b) `InterviewLoop._tool_call` THINKING branch re-delivers whenever the pending response is unspoken, without checking whether input transcription arrived since it was sent (the SAYING branch does check), so the stale nudge replaces the real decision and the answer buffer is dropped.
- **Fix (backend):** (a) reset/pause the inactivity clock on mic activity: RMS of inbound 16 kHz PCM above a small threshold in `Call.append_answer`/`pump_mic` (the per-second `got the audio from FE` accounting already sees the frames), or on Live's activity-start signal if the SDK exposes it; (b) in THINKING, if any `InputTranscript` arrived after the pending response was sent, drop the pending line (log it) and consult the Brain; a pending *nudge* is never re-delivered once the candidate has spoken. Unit tests: 25 s of mic energy with no transcript ⇒ no nudge; nudge response → InputTranscript → ToolCall ⇒ Brain consulted, no re-delivery.
- **Severity:** high. Reproducible in real use whenever a candidate starts answering right as the 60 s nudge fires. The e2e suite avoids it by running the backend with `INACTIVITY_WARN_S=35 INACTIVITY_CANCEL_S=70`: longer than the fixture's whole 32.5 s loop (10 s silence + 19.5 s speech + 3 s silence), so the clock always sees a transcription before it fires.

## 4. A split answer loses the pending line — **fixed 2026-10-23** (AMI-27)

- **Found by:** Backend agent during the real-Live check of bug 3 (interview `dev-704df1e5`).
- **Steps:** answer with a pause long enough for Live's end-of-speech detection to split it into two utterances.
- **Expected:** the interviewer responds to the whole answer.
- **Actual:** the first part is judged and a follow-up chosen; 1.1 s later the rest arrives with a second `next_line`; the duplicate rule answers it with an empty line; Live speaks 0.7 s and the follow-up is never heard.
- **Severity:** high. The candidate's answer is half-judged and the planned line is lost.
- **Decision (Manager):** a `next_line` that brings new words while the previous decision is unspoken re-judges the full answer and replaces the pending line. Decisions commit only when Live starts speaking them (THINKING→SAYING).
- **Fix:** the Brain returns a pending decision that changes no question state; the loop commits it when the bridge reports `SpeechStarted` (first approved audio for that response). A `next_line` with transcript words heard after the pending decision discards it and judges the whole answer. Speculative Flow survives a discarded decision.
- **Verified on real Live** with a 23 s answer containing a 2.5 s pause (WebRTC, port 8001). Before (dev-153cc6e6): Live split the answer; the first half got a follow-up asking for a key achievement; the second half, which named one, was never judged, and the follow-up was re-delivered 9 s later. After (dev-c5fe1163): same split; `re-judging: 33 new words since pending decision`, the follow-up was discarded, Check judged all 55 words and moved on, the decision committed when Live started speaking, only the new line was heard (fidelity 1.00), `rejudges=1`.

## 5. An acknowledgement turn ending flips the state to listening while the real line is pending — **fixed 2026-10-23** (AMI-29)

- **Found by:** Backend agent during the AMI-28/AMI-26 real-Live verification (interview `dev-aa68d15c`, run 2).
- **Steps:** answer a question; Live speaks a short acknowledgement ("Thank you.") while the Brain decides; the decision's line is sent; the acknowledgement turn completes.
- **Expected:** the interviewer state stays THINKING/SAYING until the decided line has been spoken; the inactivity clock starts after that line's playback.
- **Actual:** the acknowledgement turn's end sets the state to `listening` and starts the inactivity clock while the newer non-empty line is pending; a candidate who starts talking on that `listening` cuts the line off after ~0.9 s (fidelity 0.35 in run 2).
- **Severity:** high. Fast-talking candidates interrupt the interviewer's real question, and the inactivity clock runs during the interviewer's own line.
- **Fix direction (Manager):** the end of a turn that only carried an acknowledgement (or any audio from before the latest tool response) must not change the state or start the clock while a newer non-empty line is pending or being spoken; tie SAYING→LISTENING and `playback_done` to the turn that carried the latest response's audio.
- **Fix (Backend, AMI-29):** the bridge separates the line from acknowledgements. A turn that forwarded audio before the line was sent is an acknowledgement turn, including any of its audio after the line went out. A fresh turn whose transcript is a bare acknowledgement or non-speech (`<no speech>{pause}`) instead of the line is reclassified at its end and the state goes back to THINKING. A line spoken after an acknowledgement inside one turn is recognised by its transcript. Only the line's turn emits `SpeechStarted` and `TurnComplete(delivered=True)` and computes fidelity. The WebRTC end-of-turn marker carries its turn, so the loop ignores an acknowledgement's `playback_done`. The loop only lets a delivered turn end SAYING, start the inactivity clock, commit a decision or record the asked text. Approval carries while the line is still due, so the real line is never dropped as off-script.
- **Verified on real Live** (fast-talker probe that answers the instant it sees `state: listening`, port 8001):
  - Before (unfixed, `dev-ce60fbad`): Live produced 0.7 s of `<no speech>{pause}` after the line was sent. It was taken as the line (fidelity 0.13, "implausibly short audio") and the state went to `listening`. The probe started answering, and the real line in the next turn was interrupted after 0.6 s. The original report (`dev-aa68d15c`) is the same sequence with a held "Thank you.": `THINKING→LISTENING turn=16 spoke=0.8s`, then the line was cut at fidelity 0.35.
  - After (`dev-0ef03d0e`, `dev-9c975532`): 0 interruptions and fidelity 1.00 on every spoken turn in both runs (8 and 10 lines). In `dev-9c975532`, turn 8 "Thanks." (0.8 s) logged "acknowledgement ended while the line is pending: state and clock unchanged", and its `playback_done` was ignored. The line followed in turn 9 at fidelity 1.00, and `listening` came only after it.
- **Same pass:** Flow's acknowledgement is held to four words (`enforce_ack_limit`). An over-long acknowledgement sentence is cut to its neutral form ("Thanks for sharing that background." → "Thanks."). One fused into the question's sentence is kept, with a WARNING.

## 6. Live's input transcription returns the interviewer's own line as the answer — **fixed 2026-10-23**

- **Found by:** Backend agent in the AMI-30 smoke run 2 (interview `dev-b434f443`, port 8001, real Live, WebRTC probe with recorded answers).
- **Steps:** the interviewer asks the follow-up "Looking back at that migration, what is one thing you would do differently now?"; the candidate answers (`fu3.wav`: "His main concern was that a gradual migration would keep two systems running for months…").
- **Expected:** `heard user` is the candidate's answer; Check judges it.
- **Actual:** `heard user: "Looking back at that migration, what is one thing you would do differently now?"`, the interviewer's line word for word. Check returned `relevant=False` ("The transcript repeats the interviewer question") and moved on; the answer was lost for the decision.
- **Severity:** medium. One echo in 131 answers across every logged interview, but it costs the candidate a judged answer when it happens.
- **Not timing:** the probe's speech began 0.85 s after the interviewer's audio had fully played (server-paced playback_done 18:48:10.955, first mic energy 18:48:11.806), the same as the 0.83 s median of the 99 answers without an echo, and the probe never plays the interviewer's audio back into its mic. The echo is Live's transcription, not overlapping audio.
- **Fix (Backend):** `detect_echo` compares each answer transcript with the interviewer's last spoken line (normalised; difflib ratio ≥ 0.8, or ≥ 80 % shared words when the transcript is not much longer). A full echo is dropped: Check and Flow run on the answer's audio for that answer (the intro, which has no audio variant, moves on without the intro check). A leading echo followed by a real answer is stripped and the rest is used as text. Each case logs a WARNING `transcript echoes the interviewer's line` and counts `echo_transcripts` in the summary JSON. Tests: `backend/tests/test_echo_guard.py` (exact echo, prefix echo, genuine answer sharing words, intro).
- **Superseded 2026-10-27 by #14:** a whole-transcript echo is now not an answer (no Check or Flow on the audio); the prefix case is unchanged.


## 7. Speaking during the spoken feedback hangs the interview and loses the report — **fixed 2026-10-23** (verified with `LM_FAKE=1` and fake bridges; real-model re-check pending, Vertex returns 403)

- **Found by:** e2e spec 04b (staged bank with intro, `LM_FAKE=1`, real Live over WebRTC, backend on 8003), interview `14044e89-e599-47bc-9093-b1ef689dafbb`. Per-interview log: `backend/logs/interviews/2026-10-23T19-06-49_14044e89-e599-47bc-9093-b1ef689dafbb.log`.
- **Steps:** complete an interview on a bank with an `intro` block; keep talking (the fake mic loops `answer.wav`) while the interviewer speaks the final feedback line.
- **Expected:** the feedback line is the last line (`end: true`). If the candidate talks over it, the interview still ends as COMPLETE, the report is saved, and the page opens the report. Speech after the feedback is ignored.
- **Actual:**
  - 19:08:39.8 the feedback line starts (turn 10, `kind=feedback`, `end=True`).
  - 19:08:44.98 `state SAYING→LISTENING turn=10 reason=interrupted` after 5.6 s forwarded, 0.1 s unplayed. The loop never treats the end line as played, so it never moves FEEDBACK→COMPLETE.
  - 19:09:08 to 19:10:22 Live hears the candidate and speaks without calling `next_line`: off-script turns 12 to 17, re-prompted once, then silent.
  - The page stays on the room; `waitForURL(/report)` times out after 120 s.
  - 19:10:49 the socket closes: `ended status=ABORTED`, `report -`. The report computed at 19:08:34 (`finish … overall=1.67`) is discarded and no report row is written, though both questions were graded and saved.
- **Severity:** high. A candidate who says "thank you" during the feedback gets a hung session and loses the report.
- **Logs:** lines 147–200 of the per-interview log above (`reason=interrupted`, `off-script: turn=12…17`, `FEEDBACK→ABORTED`).
- **Suggested direction (Manager/Backend to decide):** once the feedback line has started, an interruption or its playback end completes the interview (COMPLETE, report saved, `ended` sent); later `next_line` calls get an empty line; a socket close in ANALYZING/FEEDBACK after the report is computed saves it.
- **e2e:** spec 04b now mutes the fake mic once the closing line is said (a candidate listening to the feedback), so it verifies the feedback-stage happy path. Remove that mute and add a guard spec once this is fixed.
- **Fix (Backend):**
  - The report is saved as soon as the analysis is done (on `FeedbackReady`), before the feedback is spoken, and is not saved a second time at the end.
  - An interrupted closing or feedback turn counts as heard. An interrupted feedback line ends the interview COMPLETE.
  - A delivered feedback line also completes `spoke_s + 5 s` after its turn ends if its `playback_done` never arrives.
  - Later `next_line` calls in FEEDBACK get an empty line, as before.
  - When the session ends after the closing line was committed (socket closed, End, Live failure), the interview is COMPLETE if the analysis has finished. While the analysis is still running, the status is set to ANALYZING and `ended` is sent as COMPLETE at once, so the report page polls for the report. The loop then waits for the analysis (bounded by `GRADE_TIMEOUT_S + 3 × LM_TIMEOUT_S`) and saves the report. If no report results, the original status stands.
  - An End or close before the closing line starts is still ABORTED.
- **Verified (fake LM, fake bridge):** `backend/tests/test_feedback_stage.py`. It covers the report saved before the feedback, an interrupted feedback line, speech during the feedback, a missing `playback_done`, a socket close or End after the analysis, a socket close during the analysis, and End before the closing.

## 8. A non-speech Live turn leaves the pending line unspoken; in the feedback stage the session hangs — **fixed 2026-10-23** (verified with `LM_FAKE=1` and fake bridges; real-model re-check pending, Vertex returns 403)

- **Found by:** e2e spec 01, run 3 (`LM_FAKE=1`, real Live over WebRTC, backend on 8003), interview `244939b4-0be0-4bef-8b04-c4e41dfb58c4`. Log: `backend/logs/interviews/2026-10-23T19-12-53_244939b4-0be0-4bef-8b04-c4e41dfb58c4.log`.
- **Steps:** answer the intro; the Brain returns the transition into question 1 (`Okay. Next question: FAKE FLOW.`, the fake Flow line).
- **Expected:** Live speaks the line; the room shows "Question 1 of 2" with the interviewer saying, then listening.
- **Actual:**
  - 19:13:28.66 Live's turn 4 emits 0.8 s of audio whose output transcript is `<no speech>{pause}`. The AMI-29 echo check treats it as an acknowledgement and correctly keeps the line pending: `state SAYING→THINKING turn=4 reason=not the line`.
  - Nothing then asks Live to speak the pending line. The interview sits in THINKING, with the room showing "thinking", for 33 s until the looping fake mic produces the next utterance.
  - 19:14:02.63 that utterance triggers `next_line`, the line is re-delivered, and turn 6 is again `<no speech>{pause}`, back to THINKING.
  - Spec 01's `data-state` check (`saying|listening` within 60 s) fails.
- **Reproduced with a real line (real-model run, interview `cce395f1-bd83-413e-a37e-ce2ff3698df1`, log `backend/logs/interviews/2026-10-23T19-21-41_cce395f1-bd83-413e-a37e-ce2ff3698df1.log`):**
  - 19:24:03.03 Live starts the closing line "That's all my questions, Avery. Give me a moment while I put your feedback together."
  - 19:24:03.95 its output transcript is `<no speech>{pause}`, followed by `SAYING→THINKING reason=not the line`.
  - The closing is never marked as played, so `[feedback ready]` is never sent, although the feedback was ready at 19:24:16.
  - Nothing re-prompts Live. The interview sits in the feedback stage until the socket closes at 19:25:08, then ends ABORTED, and the computed report is lost, as in #5.
  - Spec 04b fails waiting for the closing line to finish.
- **Severity:** high (raised from medium). Not specific to the fake line. In the feedback stage a silent candidate never triggers another `next_line`, so the session hangs and the report is lost. The product gap is that no re-prompt follows a non-speech turn when a line is pending.
- **Suggested direction:** when a turn ends as an acknowledgement or `<no speech>` with a line pending and no candidate speech, re-prompt Live once ("Call next_line now.") and re-deliver the line; log it; give up after one retry.
- **Fix (Backend; the Manager set at most two re-prompts):**
  - The bridge flags a turn that ended without the pending line as `TurnComplete(missed_line=True)` and logs `ended without the pending line`. This covers a `<no speech>` turn, a bare acknowledgement or an empty turn. It excludes the tool-call turn, an interrupted turn and an acknowledgement that began before the line was sent. For such a turn the bridge no longer sends its own off-script re-prompt.
  - The loop waits `MISSED_LINE_GRACE_S` (2 s), because Live often speaks the line in its next turn. If the line has not started by then, it sends "Call next_line now." and the next `next_line` re-delivers the same line without consulting the Brain.
  - With no progress `REPROMPT_WAIT_S` (8 s) after a re-prompt, or another missed turn, the loop re-prompts again, up to two times.
  - After two re-prompts the loop continues as if the line was heard. A closing line goes into the feedback stage and `[feedback ready]`, a feedback line completes, and a question line starts listening and the inactivity clock.
  - If the line was spoken while a re-prompt was in flight, the following `next_line` gets an empty say instead of an empty answer being judged.
  - `line_reprompts` and `lines_given_up` are counted in the summary JSON.
- **Verified (fake LM, fake Live session and fake bridge):** `backend/tests/test_feedback_stage.py`. It covers the bridge flagging a `<no speech>` turn and not an earlier acknowledgement, re-prompt after the grace and re-delivery, no re-prompt when the next turn carries the line, a re-prompt racing the line, the closing given up after two re-prompts reaching the feedback (the `cce395f1` sequence), and a question line given up to listening.

## 9. Spoken feedback says "no spoken responses were recorded" when the candidate answered off-topic — **fixed 2026-10-23** (verified with `LM_FAKE=1` and fake bridges; real-model re-check pending, Vertex returns 403)

- **Found by:** real-model run of spec 04b, interview `cce395f1-bd83-413e-a37e-ce2ff3698df1`.
- **Steps:** answer every question with the same self-introduction (the e2e fixture). Check correctly judges both questions irrelevant, so they close `no_answer` with no kept answers.
- **Expected:** the spoken feedback and summary say the answers did not address the questions.
- **Actual:** "Because no spoken responses were recorded during the prompts, we were unable to assess…". The analysis gets `no_answer` questions with no transcript, so it reads them as silence.
- **Severity:** low. The scores are correct, but the feedback misstates what happened.
- **Suggested direction:** pass the answer transcript (Live's, from the decision) and Check's `reason` for `no_answer` questions to the analysis, or have it describe `no_answer` as "did not answer the question".
- **Fix (Backend):**
  - Each `no_answer` question in the analysis payload now carries `answer_status`: `not_addressed` when the candidate said something (off-topic, "I don't know", a skip) or `silent`. It also carries `candidate_said` (Live's transcripts for that question) and `decision_reason` (Check's reason for closing it).
  - analyze-v2 gains one clause after the verbatim spoken-feedback block: a `not_addressed` answer is described as not answering the question, never as silence or nothing recorded. The version is now `analyze-v2.1` (DECISIONS.md).
- **Verified (fake LM):** `test_analysis_is_told_an_off_topic_answer_from_silence` checks the payload and the clause. The wording of the real analysis needs a real-model run.

## 10. "Preparing your feedback…" is not shown while grading and the analysis run — **fixed 2026-10-23** (verified with `LM_FAKE=1` and fake bridges; real-model re-check pending, Vertex returns 403)

- **Found by:** real-model run of spec 04b, interview `2202c10c-3e07-4f08-b7de-a02222d6472d` (log `backend/logs/interviews/2026-10-23T19-26-10_2202c10c-3e07-4f08-b7de-a02222d6472d.log`).
- **Steps:** complete an interview on a staged bank with real models; watch the room after the closing line.
- **Expected (docs/interview-stages.md §5):** "Live stays silent; the page shows 'Preparing your feedback'" for the 15–25 s that grading and the analysis take.
- **Actual:**
  - 19:29:12.55 the closing line has played; `state SAYING→LISTENING`, then `closing line played: waiting for the feedback`.
  - The room shows the interviewer as "listening" and no preparing notice. The page renders it only when `stage === 'feedback' && interviewer === 'thinking'` (`frontend/src/lib/room.ts` `preparingFeedback`). The backend only moves to `thinking` when Live calls `next_line` after `[feedback ready]`, about 0.5 s before the feedback is spoken.
  - Spec 04b's check (notice visible within 2 s of the closing finishing) fails.
- **Severity:** medium. The candidate sees "listening" and is invited to talk during the feedback stage, which leads into #5.
- **Suggested direction (pick one side):** the backend sets the interviewer state to `thinking` (reason "preparing feedback") once the closing has played, until the feedback starts; or the frontend shows the notice when `stage === 'feedback'`, the closing has been said, and no `feedback` line has arrived.
- **Related:** when the page went away during the analysis (the test ended), the socket close ended the interview as ABORTED and the report being computed was discarded. Same loss as in #5: a close in ANALYZING/FEEDBACK should still save the report.
- **Fix (Backend, first option):** once the closing line has played, the state goes to `thinking` (reason "preparing feedback") instead of `listening`. An empty `next_line` in the feedback stage keeps it `thinking`. The state next changes when the feedback line is spoken. The related report loss is fixed under #7.
- **Verified (fake LM, fake bridge):** `test_state_stays_thinking_from_the_closing_until_the_feedback`. No `listening` state is sent between the closing line and the feedback, including when the candidate speaks and Live calls `next_line` before the feedback is ready.

## 11. A line interrupted in its first few words is treated as an acknowledgement and re-prompted — **fixed 2026-10-23** (verified with `LM_FAKE=1` and the fake Live session; real-Live re-check pending, Vertex Flash returns 403)

- **Found by:** e2e spec 06, "talking over the spoken feedback" (`LM_FAKE=1`, real Live over WebRTC, backend on 8003), interview `b3740eac-49a7-4d85-bd75-31d75bfa5a66`. Log: `backend/logs/interviews/2026-10-23T20-04-17_b3740eac-49a7-4d85-bd75-31d75bfa5a66.log`.
- **Steps:** reach the feedback stage; start talking as soon as the interviewer starts the feedback line.
- **Expected (BUGS.md #7 fix; architecture document, per-answer loop):** an interrupted line counts as said. An interrupted feedback line ends the interview COMPLETE at once; an interrupted question line counts as asked, and the candidate's speech is the next answer.
- **Actual:**
  - 20:06:06.73 the feedback line starts (turn 11).
  - 20:06:07.34 the candidate interrupts it after 0.8 s. The bridge logs `heard "I couldn't put the", not the line …: treated as an acknowledgement`: the four-word prefix of the line passes the bare-acknowledgement test, so the line stays pending.
  - 20:06:07.37 `turn=12 ended without the pending line`. The loop re-prompts at 20:06:09.37 and again at 20:06:17.57.
  - In between, Live speaks the rest of the line ("this time. Your scores and full report are on screen now.", 3.4 s) without calling `next_line`, and it is dropped as off-script. The candidate never hears it.
  - 20:06:26.08 `line never spoken after 2 re-prompts: continuing as if heard`, then COMPLETE. That is 19 s after the interruption instead of at once; the state also flips listening→thinking→listening.
- **Severity:** medium. The session still ends COMPLETE with the report, so spec 06 passes on outcome. But the end is delayed about 20 s, Live's audio is dropped, and the same rule would re-ask any question line a candidate interrupts in its first four words, contradicting the spec.
- **Suggested direction:** in the bridge's acknowledgement check, an `interrupted` turn whose transcript is a prefix of, or matches, the start of the pending line counts as that line delivered (partially). The bare-acknowledgement rule applies only to turns that were not interrupted, or whose transcript is not part of the line.
- **e2e:** once fixed, tighten spec 06 to require `ended COMPLETE` within about 10 s of the feedback being interrupted, and no `line_reprompts`.
- **Fix (Backend, the Manager's rule):**
  - A turn that began after the tool response, and whose output transcript is the start of that response's `say`, is the line being delivered. It does not count as an acknowledgement, however short it is. The comparison is normalised, and the last word heard may be cut off. In b3740eac, "I couldn't put the" now counts as the feedback line.
  - Interrupted during such a turn: the line counts as delivered (`SpeechStarted` already fired), it is not repeated, and the candidate's speech is the next answer. An interrupted final line (the feedback, or a bank's end line) completes the interview at once; the report was already saved.
  - The acknowledgement rule still applies to audio that began before the response, and to a short transcript that is not the start of the line ("Thanks." before a line that does not open with it, `<no speech>{pause}`).
  - A turn that ends without an interruption after only the start of the line also counts as delivered, with a WARNING. Approval carries to the next turn, so a continuation is forwarded rather than dropped as off-script.
- **Verified (fake LM, fake Live session):** `backend/tests/test_feedback_stage.py`.
  - In the bridge, a question interrupted after 1, 4 and 10 words is delivered, not a missed line, and no line stays pending.
  - "Thanks." in a fresh turn is still an acknowledgement, and the line stays due. "Thanks." before the response is still an acknowledgement, even when the line opens with "Thanks.". A line cut short without an interruption keeps the rest audible.
  - Running the real bridge with the real loop, a question interrupted after 1, 4 and 10 words is not re-delivered, and the candidate's speech is judged as the next answer. The b3740eac sequence, with the feedback interrupted after four words, ends COMPLETE at once with no re-prompt and the report saved once.
  - With the rule disabled, the 1-word and 4-word bridge cases and the feedback case fail.
- **Verified by QA (e2e, `LM_FAKE=1`, real Live over WebRTC):**
  - Spec 06a: the feedback interrupted after "I couldn't put" counts as delivered, and `ended COMPLETE` arrives 0.5 s later, with no re-prompt in the feedback window (interview `2c543b6c…`).
  - Spec 06c: the line for question 1, interrupted 1 s in, is not re-delivered or re-prompted, and the candidate's speech is judged as question 1's answer (interview `8a9f1bf8…`).
  - Real-model re-check pending while Vertex Flash returns 403.

## 12. Live voices `<no speech detected>` and the gate forwards it — **fixed 2026-10-24** (AMI-31; verified with `LM_FAKE=1` and the fake Live session; real-Live re-check pending)

- **Found by:** owner's live interview `dev-a73adbe7` (log `backend/logs/interviews/2026-10-24T02-19-10_dev-a73adbe7.log`, 02:20:00.9–02:20:06).
- **Steps:** after the intro answer the Brain sends the transition into question 1; 0.5 s later Live calls `next_line` again (duplicate) and is answered with an empty line; Live then speaks.
- **Expected:** the candidate hears only the approved line.
- **Actual:** Live spoke 1.4 s of audio whose output transcript is `<no speech detected>`; the gate forwarded it because the pending line's approval had carried into that turn; the candidate heard it ("it did say speech none detected"). The #8 path then re-prompted and the real line played at fidelity 1.00.
- **Severity:** high. It breaks the document's hard constraint that the candidate never hears an unapproved line.
- **Fix direction (Manager):** in a turn carrying a pending line, hold the audio until the turn's first output-transcription chunk arrives (it arrives with the first audio chunk in every log so far) and forward only if it matches the start of the pending `say` (normalised prefix; a leading bare acknowledgement is allowed); drop placeholders such as `<no speech` and mismatches, and treat the turn as not delivered so the #8 re-prompt path runs. Cap the hold (start at 600 ms) and log the hold time per line. Also reconsider answering duplicates with an empty line, since that preceded the placeholder; choose with evidence from the logs.
- **Measured (all 105 per-interview logs, 344 Live turns with audio):**
  - In 342 turns the first output-transcription chunk was processed with or before the first audio chunk, in the same millisecond. The bridge reads a message's transcript before its audio.
  - Two turns had their transcript 1.6 s and 1.7 s late. One turn had no transcript at all. All three were real lines spoken at fidelity 1.00.
  - All 15 placeholder turns (`<no …`) had their transcript with the first audio.
- **Fix (Backend):**
  - The bridge holds the first audio of the pending line until the turn's transcript shows what it is. A normalised prefix of `say`, or one that starts with the whole `say`, is forwarded as the line (`SpeechStarted`, SAYING). Up to two leading bare acknowledgements ("Thank you.") are allowed: they play, and the line must follow in the same turn, or the rest is dropped.
  - A placeholder (`<…>`, `{pause}`) or any other speech is dropped. The turn is not delivered and counts as a missed line, so the #8 re-prompt runs. A placeholder is also dropped when no line is pending, for example after an empty say.
  - After `LIVE_GATE_HOLD_MS` (300 ms) with no transcript, the audio is forwarded unchecked. When the transcript arrives it is still checked, and a placeholder cuts the rest.
  - A second rendering of the line inside one turn is dropped.
  - Each line logs `gate: turn=N line confirmed … after Xms hold` or `dropped after Xms hold`. The turn line shows `gate=` and `hold=`. The summary JSON has `gate_hold_ms` (n/avg/median/p90/max) and `gated_drops`.
- **Duplicates:** see DECISIONS.md. A duplicate `next_line` while THINKING now gets the same `say`. An empty say had been followed by a placeholder in 4 of 16 recorded cases, including this one. The same say led to the line, spoken once, in 14 of 16, and no recorded case rendered it twice.
- **Metric:** `eos_to_tool_ms` counts once per candidate utterance, on the turn whose call it was. Duplicate calls, calls after a system text (`[feedback ready]`, re-prompts, `[silent 60s]`) and carried copies are excluded. The `next_line called` line says `eos→tool_call=-ms (not measured: …)` for them.
- **Verified (fake LM, fake Live session):** `backend/tests/test_transcript_gate.py`, 25 tests.
  - The dev-a73adbe7 sequence with an empty and with a same-say duplicate: 0 bytes forwarded, not delivered, missed line, and the real line then plays.
  - A hold released by a late transcript (200 ms), the cap forwarding unchecked then confirmed, and a late placeholder after the cap cutting the rest.
  - An acknowledgement then the line, an acknowledgement then other speech, and a mismatch from the first chunk.
  - A placeholder with no line pending, a second rendering, and an interruption during the hold.
  - The eos metric and the summary stats.
  - The duplicate rule is covered by `tests/test_interview_loop.py`. Existing bridge tests now send the transcript with the first audio, as Live does.

## 13. The room shows the whole introduction again while Maya thinks — **fixed 2026-10-26** (AMI-42 follow-up, Frontend)

- **Found by:** owner's manual interview `754f8470…` (log `backend/logs/interviews/2026-10-25T07-22-50_754f8470-9aee-49f6-a843-34dc1bf5e7ec.log`).
- **Steps:**
  1. Start an interview. The opening `say` (kind `opening`) ends with question 1.
  2. Maya finishes speaking and the state goes to `listening`. The slot correctly shows question 1 alone.
  3. Answer. The state goes to `thinking` (07:23:35.606).
- **Expected:** question 1 stays on screen until the next question or follow-up arrives.
- **Actual:** the full introduction comes back for about 3 s, until the follow-up `say` at 07:23:38.653. It does the same on every non-listening state before the first question-kind line, including any `listening → thinking → listening` flicker on the first answer.
- **Cause:** in `frontend/src/lib/room.ts`, `displayLine()` swaps the opening for question 1 only while `s.interviewer === 'listening'`. In every other state it returns `s.line`, the whole opening.
- **Fix direction (Manager):**
  - The opening fills the slot only while Maya is speaking it.
  - Once that turn ends, whatever the next state is, the slot holds question 1 and keeps it until a question, follow_up or clarify line replaces it.
  - Store this in room state, not as a per-render check. A re-delivered `say` with identical text must not re-run the fade.
- **Test:** a unit test for the reducer and `displayLine` over the exact event sequence in the log above: opening → saying → listening → thinking → follow_up, plus a thinking ↔ listening flicker before the first follow-up.
- **Fixed (Frontend, 2026-10-26):**
  - The swap now lives in the room state. `RoomState.firstQuestion` holds question 1 from the session snapshot. It is set when the meta loads and carried into Start.
  - In `reduceRoom`, when Maya's speaking turn on the opening ends (a `state` event leaving `saying`, whatever the next state), the line becomes question 1. Its kind becomes `question`, so a later greeting or a re-delivered opening can't take the line back.
  - It stays until a question, follow_up or clarify line replaces it.
  - `displayLine()` no longer checks the interviewer state; it returns the stored line, or "Preparing your feedback…" while the analysis runs.
  - A re-delivered `say` with identical text leaves the line unchanged, so the 170 ms fade does not run again.
  - Without question 1's text (no snapshot) the whole opening stays, as before.
  - Tests:
    - `room.test.ts` replays session `754f8470`'s event order, including a listening ↔ thinking flicker and the re-delivered follow-up at 07:25:03.947. The intro shows only on the two steps while Maya speaks it.
    - `MeetingRoom.test.ts` checks that thinking after the opening keeps question 1 with no fade, and that a re-delivery doesn't fade.

## 14. Echo cuts the opening off, then the echo is judged as the answer and the interview closes — **fixed 2026-10-27** (Backend; verified with `LM_FAKE=1` and fake bridges, a real speakers re-check is the owner's)

- **Found by:** owner's manual interview `3d1ffa84…` (log `backend/logs/interviews/2026-10-26T13-39-35_3d1ffa84-e374-4ceb-b99d-b3cb13ee4bfa.log`). Laptop mic, monitor speakers, no headphones. The interview has 1 question.
- **Steps:**
  1. 13:39:38.6 the opening (intro plus question 1) starts.
  2. 13:39:42.1 `mic audio for > 1 s while SAYING`: Maya's voice is coming back through the speakers.
  3. 13:39:51.7 Live ends the turn as `interrupted` (forwarded 13.2 s, fidelity 0.94). The opening is cut off near its end.
  4. Live then speaks 2.7 s off-script, which the gate drops (turn 3).
  5. 13:39:57.9 `transcript echoes the interviewer's line (whole transcript …)`. Check still runs on the audio and returns "spoke about interview structure instead of answering", `move_on`.
  6. With one question, that becomes the closing line. The owner aborted.
- **Expected:** an echo of Maya's own line is not an answer. The interrupted opening or question is re-delivered, or the room keeps listening, and the candidate gets to answer.
- **Actual:** the echo counts as an off-topic answer and the interview moves on, here to the closing.
- **Fix direction (Manager):**
  - When the candidate's whole transcript for a turn is an echo of the interviewer's line, treat the turn as no answer. Don't run Check or Flow as if it were one, and don't move on.
  - If the line was interrupted before it finished, re-deliver it with the existing #8 re-prompt path.
  - Log it, and count it in the summary.
  - Echo warnings appear in every recent session (10 on 25 Oct, 1–4 today); this is the first time one was taken as an answer.
- **Fix:**
  - A turn whose whole transcript is the interviewer's line (`detect_echo` "full") is not an answer. The Brain (`_echo_only`) runs no Check, Flow or intro check, and nothing moves on. This replaces #6's "Check and Flow use the audio", which is what judged 3d1ffa84's echo.
  - The InterviewLoop (`_echo_only`) drops the echo's audio and transcript.
  - If the last delivered line ended `interrupted`, the loop delivers it again in answer to the same `next_line` call (`say` with `redelivered: true` and the line's own kind). It is then pending like any sent line, so #8's re-prompt applies if Live skips it.
  - At most 2 re-deliveries per line, because speakers can echo it again. After that, or when the line was heard in full, the reply is an empty say and the room keeps listening. While another line is pending or being spoken, the reply is an empty say and the state stays.
  - Logged as WARNINGs: `transcript echoes the interviewer's line (whole transcript): not an answer, q=1/1 stays open (no Check or Flow)` and `echo-only turn after the line was cut off: delivering it again (1/2)`.
  - The summary JSON counts `echo_only_turns` and `echo_redeliveries`.
- **Test:**
  - `backend/tests/test_echo_only.py` replays 3d1ffa84 through the InterviewLoop: a one-question session, the opening cut off, then an echo-only transcript. The opening is delivered again, Check and Flow are not called, and question 1 stays open. The candidate's real answer is then judged and leads to the closing.
  - It also covers an echo after a line heard in full (keep listening), the cap of two re-deliveries, and an echo while the line is being spoken.
  - `test_echo_guard.py` checks the Brain: a full echo is not an answer, and the intro stays open.
  - With the echo check removed from `next_line`, all four loop tests fail.

## 15. The final analysis times out, so there is no spoken feedback — **fixed 2026-10-27** (Backend; verified with `LM_FAKE=1`, a real-model re-check is the owner's)

- **Found by:** owner's manual interview `d50b3334…` (log `backend/logs/interviews/2026-10-26T13-40-51_d50b3334-ab30-4c38-b04c-0e3703c0365a.log`).
- **Actual:** three tries, each cut off by the 20 s `LM_TIMEOUT_S`:
  - `AnalysisV5Output attempt=1 fail 20000ms TimeoutError`
  - attempt 2 failed the same way
  - attempt 3 failed the same way

  Then `final analysis failed` at 13:43:04, and Maya said "I couldn't put the spoken feedback together this time."
- **Cause:** the analysis input keeps growing with every earlier session (analyze-v6, AMI-45). Measured `analysis_ms` per summary:

  | When | analysis_ms |
  |---|---|
  | 23 Oct | 8.4 s to 11.9 s |
  | 24 Oct | 12.7 s to 15.9 s |
  | 25 Oct | 18.2 s |
  | 26 Oct 13:45 | 17.5 s |

  A 20 s cap was bound to fail.
- **Fix direction (Manager):**
  - Give the analysis its own timeout, about 60 s like grading, and adjust the outer wait (`brain.py` ~1561).
  - If the in-call analysis still fails, retry it once after the call with a long timeout, so the report is still complete.
  - Log the input size (sessions, tokens) beside `analysis_ms`.
- **Fix:**
  - `ANALYSIS_TIMEOUT_S=60` per attempt, with two attempts in the call (`ANALYSIS_RETRIES=1` in `app/lm/analyze.py`). Every analysis prompt version uses it. `LM_TIMEOUT_S=20` stays for Check, Flow and the intro check.
  - The wait in `_end_in_feedback_stage` is `GRADE_TIMEOUT_S + analysis_budget_s()`: every in-call attempt, the pauses between them, and 5 s.
  - When both attempts fail, the fallback line is spoken, but the fallback report is not saved early.
  - After the call, `Brain.retry_analysis` runs the analysis once more with `ANALYSIS_RETRY_TIMEOUT_S=120`. `ended` (COMPLETE) is sent first. The session stays `ANALYZING`, so the report page waits as it already does, then shows the complete report.
  - If the retry fails too, the report keeps "Written feedback is unavailable because of a system error."
  - Logged: `analysis input version=v6 questions= earlier_sessions= open_areas= previous_attempts= other_sessions= chars= timeout=60s attempts=2` before each call, then `finish … analysis=…ms sessions= open_areas= prompt_tokens=` and the retry's outcome.
  - The summary JSON adds `analysis_input` (earlier_sessions, open_areas, previous_attempts, prompt_tokens), `analysis_failed` and `analysis_retry` ({ok, ms}).
- **Test:** `backend/tests/test_analysis_timeout.py`, with times scaled 1:100 and a fake LM delay per schema (`fake.delays`).
  - A 25 s analysis fails at the old 20 s timeout and succeeds at the new one. Through the loop, the spoken feedback with the score still arrives.
  - A session ending during a slow analysis keeps its report past the old bound.
  - A failed in-call analysis is retried after the call: `ended` goes out first, then one report with the full analysis is saved.
  - The retry uses the long timeout. A failed retry keeps the fallback report. Leaving after the fallback still retries. A successful analysis is not retried.
  - With the old bound or without the retry, five of these fail.

## 16. On wide screens the pre-join (and room) columns sit at opposite edges — **fixed 2026-10-27** (Frontend)

- **Found by:** owner, screenshot of Before you start at about 2000 px wide.
- **Actual:** the text column sits at the left edge and the camera preview at the right edge, with roughly 1000 px of empty space between them.
- **Expected:** the two columns stay together. Cap the content width (about 1200–1280 px) and centre it. The room uses the same grid, so check it the same way.
- **Also:** in the screenshot, the "You" label on a light camera image is unreadable (white on white). It needs a scrim or text shadow on the preview and the self-view.
- **Fix:**
  - Past 1440 px, Before you start (`PreJoin.svelte` `.body`) and the room's question-first grid (`MeetingRoom.svelte` `.stage`) stop growing at 1440 px, which leaves a 1280 px content box, and centre. The room's end-of-call messages line up with the question.
  - Up to 1440 nothing changes: the left edge is still 96 px at 1440.
  - "You" sits on a small dark label background (`SelfView.svelte`, rgba(15,16,18,.72), radius 4, no gradient) on both the preview and the room's self-view. The mic level bars open inside it only while Maya listens.
- **Test:**
  - `test:layout` adds 2560×1440 to the room sizes (1920×1080 was already there).
  - A new "wide screens keep the columns together" case runs at 1440, 1920 and 2560 on both screens: the columns stay ≤ 240 px apart, the block is centred within 48 px, and the left edge is 96 px at 1440.
  - With the cap removed, the 1920 and 2560 cases fail.

## 17. The slot shrinks the intro to question 1 alone, which the owner doesn't want — **fixed 2026-10-27** (Frontend, owner decision 2026-10-27)

- **Found by:** owner's manual test: "after saying the intro and asks the question, the front shifts to just the first question which is wrong."
- **Expected (owner's choice):** the whole opening (intro plus question 1) appears when Maya starts speaking. It stays through listening, thinking and any flicker, until the next question, follow_up or clarify line replaces it. Nothing shifts in between.
- **Actual:** since the bug-13 fix, the slot swaps to `firstQuestion` once the opening turn ends.
- **Fix direction:**
  - Drop the swap to `firstQuestion`; the opening is held exactly like any other question line.
  - Keep the bug-13 guarantees: no re-fade on re-delivery, and the intro never comes back after a later line has replaced it.
  - Update the room tests, including the `754f8470` replay, to expect the opening held through thinking.
- **Fix:**
  - `room.ts` no longer swaps the line when the opening turn ends: `openingSpoken` and `RoomState.firstQuestion` are gone, and `SessionMeta.firstQuestion` with them. The opening is held like any other question line until a question, follow-up or clarification replaces it.
  - The bug-13 guarantees still come from `takesLine`: once a question kind holds the line, an opening kind (re-delivered or not) never takes it back. A re-delivered line with the same text leaves the line unchanged, so it doesn't fade.
- **Test:**
  - The `754f8470` replay now expects the opening at every step from the `say` to the follow-up, through listening, thinking and the flicker. It also expects question 1 never to show on its own.
  - A reducer test covers a re-delivered opening during the hold and after a question has replaced it.
  - The room component test checks the opening stays, with no fade, through listening and thinking.

## 18. The room calls every residency interviewer "Dr" — **fixed 2026-10-27** (Frontend, AMI-46)

- **Found by:** Backend agent while seeding the residency starters (AMI-46). Personas start "Dr. Daniel Reyes, …".
- **Cause:** `personaName()` (`frontend/src/lib/room.ts:169`) cuts at the first `, . ; : ( — – -`, so "Dr. Daniel Reyes, …" gives "Dr". The avatar initial (`MeetingRoom.svelte:474`) takes the label's first letter, so every one of them shows "D".
- **Actual:**
  - room label "Dr · speaking";
  - "Dr is joining…" and "Dr replies when you stop speaking.";
  - Before you start: "Dr will ask 6 questions…" and "so Dr's voice…".
- **Expected:**
  - The name is "Dr. Daniel Reyes": keep a leading title (Dr., Prof., Mr., Mrs., Ms., Mx.) and cut at the first comma or other separator after the name.
  - The avatar initial is the first letter after the title, e.g. "H" for Dr. Helen Okafor.
  - Every place that uses the name follows. Personas without a title ("Maya, a warm…") are unchanged.
- **Test:** update `room.test.ts:294`, which currently expects 'Dr', and add cases for all 8 residency personas plus Maya.
- **Fix:**
  - `personaName()` keeps a leading Dr, Prof, Mr, Mrs, Ms or Mx (with or without the full stop) when a capitalised name follows it, then cuts at the first separator after the name. "Dr. Daniel Reyes, …" now gives "Dr. Daniel Reyes". A title with no name after it gives no name, so the room says "Interviewer".
  - The new `personaInitial()` gives the avatar letter after the title ("H" for Dr. Helen Okafor).
  - The room's label, "… is joining…", "… replies when you stop speaking." and Before you start's two lines all use that name.
  - The interviews list's persona line and the report's "with …" meta cut the persona at its first ". " in the same way, so they also showed "Dr". Both now use `personaLead()`, which skips the title's full stop.
- **Test:**
  - `room.test.ts` checks all 8 residency personas, with their text read from `docs/content/residency-starters.md`, for the name, the initial and the first sentence. It also checks Maya, Prof, Ms, a title with no name, and the fallback.
  - `MeetingRoom.test.ts` checks the Before you start lines, the label, the avatar "H", "is joining" and the listening hint with "Dr. Helen Okafor".
  - At 360 px, the longest names ("Dr. Sarah Lindqvist", "Dr. James Whitfield") fit on the name line with the voice bars.

## 19. The backend image can't read its code when the VM clone was made under a restrictive umask — **fixed 2026-10-31** (Backend; the owner's next rebuild confirms it)

- **Found by:** Manager during the first deploy (2026-10-30). The repo was cloned on the VM in a shell with `umask 077`, so every file was mode 600. The image's `COPY` kept those modes, and the container's non-root user hit `PermissionError: [Errno 13] Permission denied: '/app/app/__init__.py'` in a restart loop.
- **Workaround applied:** `chmod -R u=rwX,go=rX ~/ai-mock-interview` on the VM, with `deploy/.env.production` and `deploy/.env` kept at 600, then a rebuild. It is healthy now.
- **Fix direction:** make the image independent of host file modes. Use `COPY --chmod=a+rX` (or `--chown` to the app user) for the code. Add a `deploy/README.md` note that the clone must be readable, and a build-time check that fails fast when it isn't.
- **Fix:**
  - `deploy/Dockerfile` runs `chmod -R u=rwX,go=rX /app/app` right after `COPY app ./app`, so the code is root-owned and world-readable whatever the clone's modes. It works on any builder; symbolic `COPY --chmod` needs a newer Dockerfile frontend.
  - Then, as the app user, `RUN ENV=development python -c "import app.main"` fails the build, not the container, if the tree can't be read or imported.
  - `deploy/README.md` notes that a strict-umask clone builds fine and that `deploy/.env*` stay at 600.
  - `tests/test_deploy.py` pins the order of the COPY, chmod, USER and import steps.

## 20. Real browsers can't open the WebSocket to the DuckDNS backend — **open** (Frontend + Backend, AMI-55)

- **Found by:** owner, 2026-10-31, on the deployed site (https://ai-mock-interview-3he.pages.dev), in Windows Firefox 159, Windows Chrome and a phone on a mobile network (172.99.190.209).
- **What fails:**
  - **The API works on every device:** sign-in, `GET /api/*` and `POST /api/sessions` all return 200 or 201, and the opening is generated.
  - **The WebSocket fails on every device:** `wss://ami-backend.duckdns.org/ws/call` fails at once (Firefox console test: `ERROR`, then `CLOSE 1006`) or never leaves the device (phone stuck on "Maya joining…"). In most attempts **nothing reaches Caddy or the backend**.
- **What works:** from the same PC and public IP (154.57.218.220), headless Chrome and Firefox in WSL and Windows PowerShell's `ClientWebSocket` all open it. One full real interview ran: offer and answer, WebRTC audio both ways, Maya spoke.
- **Ruled out:**
  - the server, CORS, TLS and Caddy's HTTP/1.1 upgrade (101 with curl);
  - IPv6 (no AAAA record);
  - Windows proxy and hosts file;
  - antivirus (only Defender; PowerShell works);
  - JWT lifetime (3600 s, ES256, and the backend accepts a fresh token).
- **Also done:** HTTP/3 advertising was turned off in Caddy on the VM (`servers { protocols h1 h2 }`, so no `Alt-Svc`), because UDP 443 is closed in the GCP firewall. The owner still has to confirm whether this helped.
- **Fix (AMI-55):** browsers only talk to the Pages origin. Cloudflare forwards `/api/*` and the `/ws/call` WebSocket to the VM server-to-server, with a client keep-alive for Cloudflare's 100 s idle WebSocket timeout. WebRTC media stays direct to the VM.
- **Frontend fix (AMI-55, 2026-10-31, waiting for deploy):**
  - The browser now talks only to the Pages origin, with `/api` relative and the socket at `wss://<page host>/ws/call`. `src/hooks.server.ts` forwards both to `BACKEND_ORIGIN`.
  - The room sends a ping every 25 s.
  - A socket that never opens shows "Couldn't connect to the interview server" instead of hanging.
  - Verified locally through `wrangler pages dev --binding BACKEND_ORIGIN=http://127.0.0.1:8000` against the local backend:
    - `/api` 401s come through with their bodies;
    - Node's built-in WebSocket client and Chromium both open `/ws/call` through the proxy, and the backend's close 4401 comes back through it;
    - with the backend stopped, the room shows the connect error with close 1006.
  - Still to do: setting `BACKEND_ORIGIN` on Pages and a real-browser check after deploy.
