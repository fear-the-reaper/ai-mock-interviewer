# End-to-end suite (AMI-19)

Headed Chromium with a fake microphone (`fixtures/answer.wav`, looped) against the real stack:
SvelteKit room over WebRTC, `/ws/call` with a Supabase JWT, Gemini Live, REST + Supabase persistence.

## The owner's run

Only the owner runs this suite, because it opens real Gemini Live sessions and agents make no real Gemini or Gemini Live calls (CLAUDE.md rule 8; agents may call Supabase). Agents write and type-check specs only.

**Wave 10 prerequisite:** migration 0003 (`backend/supabase/migrations/0003_interview_builder.sql`: questions, interviews, sessions, profiles) must be applied before running. The Manager applies it when Wave 10 is complete. Until then global setup fails on `/api/questions`. Migration 0002 (the starter rubric) is already applied.

1. **Terminal 1, backend on port 8000:**
   ```bash
   cd backend && ALLOW_REAL_MODEL_CALLS=1 DEV_ROOM=0 LM_FAKE=1 INACTIVITY_WARN_S=15 INACTIVITY_CANCEL_S=30 .venv/bin/uvicorn app.main:app --port 8000
   ```
2. **Terminal 2, frontend on port 5173:**
   ```bash
   cd frontend && npm run dev -- --port 5173
   ```
3. **Terminal 3, the suite** (headed; about 17 minutes):
   ```bash
   make e2e ALLOW_REAL_MODEL_CALLS=1
   ```

One spec or file alone: `cd tests/e2e && npx playwright test 07-name-required.spec.ts`, under the same approval.

**The model-free subset** never opens a room, so it makes no Gemini or Gemini Live call. Agents may run it against a backend with `LM_FAKE=1` and no `ALLOW_REAL_MODEL_CALLS`, which also refuses Live sessions. It covers 07, 08a, 09b, 10b, 11 and 15; it uses Supabase only:
```bash
cd tests/e2e && npx playwright test 07-name-required.spec.ts 08-starters.spec.ts 09-history.spec.ts 10-signup.spec.ts 11-profile-gate.spec.ts 15-tag-filters.spec.ts \
  --grep "account without a name|API refuses a session|sees the starter questions|Show older sessions|field errors inline|Complete your profile|row tag filters"
```
The backend allows CORS only from `http://localhost:5173` (backend/app/main.py). A frontend on another port, for example while 5173 is in use, gets "Failed to fetch" on every API call. Gemini Flash is never called (`LM_FAKE=1`). Gemini Live and Supabase are real, and so is Gemini TTS when the fixtures are rebuilt.

## Run

**Real model calls, owner only.** The suite drives real Gemini Live, and spec 04b with `LM_FAKE=0` drives real Flash. Since 2026-10-24 the project rule is: no automated real-model runs without the owner's explicit go-ahead. Google Cloud Trust & Safety suspended Agent Platform on the project after heavy automated agent traffic, and the owner has appealed. So:
- `make e2e` refuses unless `ALLOW_REAL_MODEL_CALLS=1` is set.
- A backend under `LM_FAKE=1` refuses Gemini Live sessions without that flag.
- `make_fixtures.py` refuses its Gemini TTS step without it (`make_fixtures.py speech` makes no model call).
Agents do not set the flag themselves; the owner runs `make e2e ALLOW_REAL_MODEL_CALLS=1` or approves a specific run.


Terminal 1 (backend; `LM_FAKE=1` keeps Check/Flow/grading canned and free, Live is always real):

```bash
cd backend && ALLOW_REAL_MODEL_CALLS=1 DEV_ROOM=0 LM_FAKE=1 INACTIVITY_WARN_S=15 INACTIVITY_CANCEL_S=30 .venv/bin/uvicorn app.main:app --port 8000
```

Terminal 2 (frontend): `cd frontend && npm run dev -- --port 5173` (frontend/.env must point PUBLIC_API_URL / PUBLIC_WS_URL at that backend).

Terminal 3: `make e2e ALLOW_REAL_MODEL_CALLS=1` (owner only; or `cd tests/e2e && npx playwright test` with the same approval). Variables, all optional:

| Variable | Default | Meaning |
|---|---|---|
| `E2E_BASE_URL` | `http://localhost:5173` | frontend |
| `E2E_API_URL` | `http://localhost:8000` | backend |
| `E2E_EMAIL`, `E2E_PASSWORD` | throwaway user per run | Supabase test user; created/confirmed with the backend's secret key via `ensure_user.py` (never in browser code), deleted after the run when generated |
| `E2E_HEADLESS` | unset (headed) | `1` for headless |
| `E2E_START` | `ui` | `api` creates the session with `POST /api/sessions` instead of the interview page's Start button |
| `E2E_SIGNUP_EMAIL` | throwaway `@example.com` | the address spec 10 signs up with; use one the project's mailer accepts (Supabase's default mailer may refuse outside addresses, and the spec then skips with the reason) |
| `E2E_FULL_NAME` | `Avery Quinn` | the test account's `full_name`; spec 05 checks the opening uses its first name. Passed to `ensure_user.py` from `env.ts` |
| `PUBLIC_SUPABASE_URL`, `PUBLIC_SUPABASE_ANON_KEY` | from `frontend/.env` | sign-in |

Why 15/30 s timers: `answer.wav` loops with 19.25 s of speech (10.25–29.5 s) and a 13 s silent gap
across the loop boundary (3 s trailing + 10 s leading silence). `INACTIVITY_WARN_S` must sit inside
that window:
- above 13 s, so the answer specs never get a nudge during the fixture's own silence;
- below 19.25 s, so a regression of BUGS.md #3 (clock not reset by mic energy during a long answer)
  nudges mid-answer and fails the suite.

Shorter timers such as 5/10 cancel the completed-interview spec inside the 13 s gap. Spec 03 (silent
mic) waits for the banner at 15 s and the cancellation at 30 s.

Regression guards: the default UI start path covers BUGS.md #2; global setup uses the access token
immediately after sign-in, which covers BUGS.md #1.

## Specs (Wave 10)

Global setup seeds the main user through the Wave 10 API (docs/wave10-product.md §2): a rubric, two
questions (`POST /api/questions`) and one interview "E2E general" with a persona (`POST
/api/interviews`). Every spec starts a **session** of an interview: the interview page's Start
button (or `POST /api/sessions`), then "Before you start" ("Check your mic and camera") and
"Start interview". There is no intro stage: the persona-written opening (`say` kind `opening`)
introduces the interview and ends by asking question 1.

The room after the AMI-42 redesign has no question counter, stage chip, captions, orb, "Recording…"
pill or Done-answering button; answers end on Live's silence detection. The large line
(`question`) is the current question: the latest `say` of kind question, follow_up or clarify; the
opening while it plays; question 1 alone once the opening has played; "Preparing your feedback…"
during the analysis. Below it, "Maya · speaking|listening|thinking" is `interviewer` with that
`data-state`. Specs read which question is open from the WebSocket's `progress` events. Leave asks
for confirmation. Reports are at `/sessions/{id}/report`. The interview's page is its editor, and the
home page redirects to Interviews, which lists "Recent sessions".

| Spec | Checks |
|---|---|
| 01 | "Start interview", the opening, then question 1 alone as the room's line (the opening has played); progress 1 of 2; the interviewer speaking or listening; the room title and persona name |
| 02 | a spoken answer moves the interview to question 2 (`progress` events) |
| 03 | silent mic after the opening: inactivity banner at 15 s, then the cancelled screen, and the report page's cancelled banner |
| 04a | Leave, with its confirmation, during the opening: ended screen (ABORTED) |
| 04b | feedback stage with the fake mic still looping: the closing line, "Preparing your feedback…" as the room's line and no "listening" until the feedback is spoken (BUGS.md #10), the spoken feedback, `ended COMPLETE`, then the redesigned report: overall score, score bars, one row per question in "Question by question", "Take it again" |
| 05 | the opening greets the candidate by the account's first name and does not use the surname |
| 06a | guards for BUGS.md #7 and #11: the candidate talks over the spoken feedback (fixtures/speech.wav played on cue); `ended COMPLETE` within 10 s of the interruption, no re-delivery and no re-prompt of the feedback line, then the report |
| 06b | guard for BUGS.md #7: Leave after the closing line has started; `ended COMPLETE` and the report (a Leave before the closing starts is ABORTED, spec 04a) |
| 06c | guard for BUGS.md #11: every answer is scripted; the candidate starts talking 1 s into the line for question 2. That line is not re-delivered or re-prompted, and the speech is judged as question 2's answer (the next line is the closing) |
| 07 | name mandatory, on an account with a profile but no name in its token: Start on the starter interview's page asks for the name (Start disabled until one is typed; not saved); `POST /api/sessions` returns 422 `name_required`, and no session is created |
| 08 | starter content, on a fresh account with nothing of its own: `/questions` (4), `/interviews` (1) and `/rubrics` (1) show starter rows with the "Starter" badge and no Delete; DELETE on a starter question, interview or rubric and PATCH on the starter interview return 403; the starter interview's page (its editor, read-only: no "Add from library") lists its 4 questions and starts a session that opens with the opening |
| 09a | "Recent sessions" on Interviews (`/` redirects there): the newest completed session has status COMPLETE and its score ("3.0"), and its link opens the report with the same score. If none exists, the spec runs one first |
| 09b | "Show older sessions", on the fresh account, topped up to 21 sessions through `POST /api/sessions` (rows only, never joined): page one shows 20 rows; the button loads the rest and disappears; rows without a report show "–" and no link |
| 10a | sign-up collects first and last name, date of birth, country, email and password, then shows `/signup/check-email` with the address, Resend and Back to sign in. The account is deleted afterwards. Skipped, with the reason, when the project signs users in at once (Confirm email off) or the mailer refuses the address |
| 10b | sign-up with invalid fields shows the errors inline and stays on the form |
| 11 | profile gate, on an account with no profile row: any page sends it to "Complete your profile"; missing fields are reported inline; once saved it goes back to the page it wanted, and the gate does not come back |
| 12 | builder: two questions with key points and a unique tag on `/questions`, then an interview with a title, persona, both questions in order (from "Add from library") and the seeded rubric on `/interviews/new`; its page (the editor) shows the saved values, and a session of it starts with its first question. The rows are deleted afterwards |
| 14 | progression: a second completed session of the seeded interview has `GET /api/interviews/{id}/progress` with both attempts (oldest first) and the "Your progress on this interview" section (`progress-section`) on its report |
| 15 | tag filters on Interviews and Questions: a row's tag pill narrows the list to that tag and selects its pill, clicking it again returns to All, `?tag=` opens the page filtered, and an unused tag shows the empty state. No room is opened |

Still pending (the specs follow docs/wave10-product.md and will be adapted when they land): the persona-written opening and closing (AMI-38) and `profile_required` on `POST /api/sessions` (AMI-36). The redesigned report shows no spoken-feedback or interview-summary section, so no spec checks them; spec 14 checks the progress section.

Re-prompt checks read the backend's per-interview log (`interviewLogLines`) and only count lines in
the window of the line under test, because the BUGS.md #8 mechanism can legitimately re-prompt an
earlier line that Live did not speak (`<no speech>`). They are skipped, with a note in the test's
annotations, when the backend's logs are not on this machine.

Global setup creates up to four accounts with `ensure_user.py`: user metadata (first and last name, full name, date of birth, country) plus a `public.profiles` row, written with the backend's secret key. Teardown deletes the generated ones:
- **The main user:** `E2E_EMAIL` / `E2E_PASSWORD`, or a throwaway account. Named, with a profile and the seeded rubric, questions and interview. Used by specs 01–06, 09a and 12–14.
- **A nameless throwaway account:** a profile row, but no name in its token (`create --no-name`). Spec 07.
- **A throwaway account without a profile:** a name, but no profile row and too little metadata for the app to create one (`create --no-profile`). Spec 11.
- **A fresh named throwaway account with nothing of its own:** specs 08 and 09b.

Their sessions are saved as `state/auth.json`, `state/auth-nameless.json`, `state/auth-noprofile.json` and `state/auth-fresh.json`, and removed after the run. The room's "Your name is required" screen (close 4422) is not reached e2e, because an account without a name cannot create a session. It is covered by unit tests: `frontend/src/lib/room.ts` and `backend/app/routes/call.py`.

Specs read the server's events from the room's WebSocket (`recordEvents` in helpers.ts), so they keep
working across the navigation to the report. Spec 06 makes the mic scriptable (`scriptableMic`): the
page gets a mix of Chromium's looping fake file, behind a gain the spec can turn off, and
fixtures/speech.wav played on cue. `make_fixtures.py speech` rebuilds that clip from answer.wav
without a model call.

Fixtures: `ALLOW_REAL_MODEL_CALLS=1 backend/.venv/bin/python tests/e2e/make_fixtures.py` (Gemini TTS, owner only; uses the app's ADC path). `make_fixtures.py speech` rebuilds `speech.wav` from `answer.wav` without a model call.
Bugs found by the suite: `BUGS.md`.
