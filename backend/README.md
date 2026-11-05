# Backend — AI Mock Interviewer

One FastAPI process. Each interview runs two actors: a **Gemini Live** session that hears, detects end of turn and speaks, and the **Brain** that decides every word through the `next_line` tool. Four Flash calls do the thinking: Check and Flow on every answer, grading per question in the background, one final analysis at the end. The backend does all the arithmetic.

Spec: `../ai-mock-interviewer-build-2.md`. Plan and tickets: `../IMPLEMENTATION_PLAN.md`, `../tickets/`.

## 1. Install

Requires Python 3.12 and [uv](https://docs.astral.sh/uv/). From the repo root:

```bash
make backend-install        # creates backend/.venv and installs app + dev tools
```

For the terminal microphone client (Checkpoint 2) you also need PortAudio and the `mic` extra:

```bash
sudo apt install libportaudio2
cd backend && uv pip install --python .venv/bin/python -e ".[mic]"
```

## 2. Configure

**Rule: no hardcoded credentials anywhere in the codebase** (see `../CLAUDE.md`). Secrets live only in `backend/.env` (git-ignored) or the environment; `../scripts/check_secrets.sh` runs with `make test` and fails on anything that looks like a key, token, password or private key.

Create `backend/.env` (copy the backend block of `../.env.example`). Settings are read by `app/config.py`; every value can also come from the shell environment, which wins over the file.

### Required now (Track A: CLI, mic client, dev room)

| Variable | What to put | Notes |
|---|---|---|
| `GOOGLE_CLOUD_PROJECT` | your GCP project id | Vertex AI API must be enabled |
| `GOOGLE_CLOUD_LOCATION` | `us-central1` | region for the Live session; `gemini-3.8-live` is regional |
| `LM_LOCATION` | `global` | location for the Flash calls; Gemini 3.x Flash models answer only via `global` (2.5 Flash also works regionally). Empty = same as above |
| `LM_MODEL` | `gemini-3.6-flash` | used for Check, Flow, grading and final analysis; `gemini-2.5-flash` stopped resolving for this project on 2026-10-22 |
| `LIVE_MODEL` | `gemini-3.8-live` | the Live voice session; only the mic client and dev room use it |

Authentication is Application Default Credentials, not a key in `.env`:

```bash
gcloud auth login
gcloud auth application-default login
gcloud config set project <GOOGLE_CLOUD_PROJECT>
gcloud services enable aiplatform.googleapis.com
```

### Required later (Track B: REST, WebSocket auth, persistence)

| Variable | Where to find it |
|---|---|
| `SUPABASE_URL` | Supabase project → Settings → API |
| `SUPABASE_SERVICE_KEY` | same page, the `service_role` key (server only, never shipped to a browser) |
| `SUPABASE_JWT_SECRET` | Settings → API → JWT Settings |

Leave these empty until the Supabase tickets land; nothing in Track A reads them.

### Tunables (defaults shown)

| Variable | Default | Meaning |
|---|---|---|
| `INACTIVITY_WARN_S` | `60` | silent seconds before the "Are you still there?" nudge |
| `INACTIVITY_CANCEL_S` | `120` | total silent seconds before the interview is cancelled |
| `VAD_SILENCE_MS` | `2000` | Live end-of-speech silence; tune 1500–2500 with real users (see the A/B note below) |
| `LM_TIMEOUT_S` | `20` | per-attempt timeout for Check / Flow / the intro check |
| `DECISION_DEADLINE_S` | `12` | once Check has answered, Flow gets until this; then the raw next question is spoken |
| `CHECK_INPUT` | `text` | Check runs on Live's input transcript; `audio` = the document's original behaviour. Falls back to audio when the transcript is missing or implausibly short |
| `FLOW_INPUT` | `text` | Flow runs on text (it only needs context and the next question) |
| `TRANSCRIPT_MIN_WORDS_PER_10S` | `4` | below this density the transcript is distrusted and audio is used |
| `SPECULATIVE_FLOW` | `1` | precompute Flow when a question opens; with `FLOW_MODE=fresh` it is only the deadline fallback |
| `FLOW_MODE` | `fresh` | `fresh`: Flow runs on every answer alongside Check, so the transition can build on what was just said (waited for only on a move-on). `speculative`: the AMI-25 precomputed line is spoken |
| `FLOW_PROMPT` | `v5` | `v5` (AMI-38, docs/interview-stages.md §6): flow-v4.1's rules under the interviewer persona layer, with the next question's categories; `v4.1`, `v4`, `v3` (AMI-28) and `v2` (AMI-25) stay selectable |
| `CHECK_PROMPT` | `v4` | `v4` (AMI-38): check-v3 (the candidate context and a per-answer `note`) under the interviewer persona layer, with the question's categories; `v3` and `v2` stay selectable |
| `VOICE_PROMPT` | `v3` | Live's system instruction; `v3` (AMI-38) is voice-v2's rules under the interviewer persona, spoken in its tone and pace; `v2` adds `[feedback ready]`; `v1` original |
| `ANALYZE_PROMPT` | `v6` | the spoken-feedback analysis, which is the report's evaluation: `v6` (AMI-45) gets every earlier completed session of the user (newest first, up to 20, with what was discussed and its improvements) and the open improvement areas, and the report carries `tracking` as of its session; `v5` (AMI-44: the last 3 attempts plus 5 other sessions), `v4`, `v3` and `v2` stay selectable. Check one real analysis with `make analyze-replay ALLOW_REAL_MODEL_CALLS=1 REPORT=…` (owner only) |
| `NAME_EVERY_N_LINES` | `3` | the candidate's name (from the account or the dev room's name field, never a transcript) is used at most once every N interviewer lines |
| `LM_RATE_LIMIT_BACKOFF_S` / `_BACKOFF_MAX_S` / `_MAX_RETRIES` | `0.5` / `4` / `4` | a 429 is retried on `LM_MODEL` with exponential backoff and jitter (0.5 s, 1 s, 2 s, 4 s, ±20 %), only while the call's deadline leaves at least 1 s; the summary JSON counts 429s |
| `LM_FALLBACK_MODEL` / `LM_FALLBACK_LOCATION` | empty (off) / `global` | when set explicitly, a second 429 sends the call once to this model. Off by default: **switching models on rate limits must not be used to get around quota** |
| `ALLOW_REAL_MODEL_CALLS` | `0` | the owner's explicit opt-in for real Vertex calls from test paths: Live under `LM_FAKE=1` (e2e, `make mic`), `make e2e`, `make calibrate`. Tests block `genai.Client` unless it is set with `CALIBRATE=1` |
| `LIVE_GATE_HOLD_MS` | `300` | AMI-31: the bridge holds the first audio of the Brain's line until Live's output transcript shows it is that line (placeholders such as `<no speech detected>` and other speech are dropped and the line is re-prompted); after this long without a transcript the audio plays and is checked when the transcript comes. The summary JSON reports `gate_hold_ms` and `gated_drops` |
| `LIVE_THINKING_BUDGET` | `0` | thinking tokens allowed for Check and Flow; `-1` = model default. Grading and analysis always use the default |
| `INTERVIEW_LOGS` | `1` | one DEBUG log + `.summary.json` (+ `.report.json` on completion) per interview |
| `LOG_DIR` | `logs` | where those files go (`logs/interviews/`), relative to `backend/` |
| `GRADE_TIMEOUT_S` | `60` | per-attempt timeout for grading |
| `ANALYSIS_TIMEOUT_S` | `60` | BUGS.md #15: per-attempt timeout for the final analysis, two attempts in the call (its input carries every earlier session; about 18 s on 26 Oct). The log line `analysis input` gives its size, `finish … sessions= prompt_tokens=` the result |
| `ANALYSIS_RETRY_TIMEOUT_S` | `120` | when both in-call attempts fail, the spoken feedback falls back and the analysis is tried once more after the call with this timeout; `ended` goes out first and the report page waits for the report. The summary JSON has `analysis_failed` and `analysis_retry` |

**End-of-speech A/B (AMI-26).** With Check near 1.5 s, Live's 2 s end-of-speech silence is the largest wait left. To compare, run one interview at `VAD_SILENCE_MS=2000` and one at `1500`, then `make latency-report`: its summary table shows each run's VAD setting, decision wait and re-judge count. A shorter silence cuts the pause but splits more answers at thinking pauses, which shows up as re-judges (AMI-27). Keep 1500 only if re-judges and `[silent 60s]` nudges stay rare.
| `LM_FAKE` | `0` | `1` replaces every Flash call with canned outputs (tests, offline CLI); Live has no fake, so a backend under `LM_FAKE=1` refuses Live sessions unless `ALLOW_REAL_MODEL_CALLS=1` |
| `LOG_LEVEL` | `INFO` | `DEBUG` also logs full prompts, raw model JSON and every Live message |
| `DEV_ROOM` | `0` | `1` enables the unauthenticated `/dev` page and `/ws/dev` socket |
| `ENV` | `development` | AMI-53: `production` refuses `DEV_ROOM=1` and `LM_FAKE=1` at startup, requires https `CORS_ORIGINS`, serves no `/docs`, and defaults `ICE_SERVERS` to Google STUN. The startup log names the env, the origins, the ICE hosts (never credentials) and the interview log directory. Deployment: `deploy/README.md` |
| `MAX_CONCURRENT_INTERVIEWS` | `0` | AMI-58: the most interviews at once (`/ws/call` and the dev room together). The next one closes 4429 `interviewer busy` before anything starts, and its session stays `IN_PROGRESS` so the same session reconnects later. 0 = no cap; production on the e2-micro: 1 (`tests/load/RESULTS.md`) |
| `CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | browser origins allowed to call the API, comma-separated (scheme and host only; no `*`); production: the Pages URL |
| `ICE_SERVERS` | empty | WebRTC STUN/TURN, a JSON list of `{urls, username?, credential?}` used by aiortc and returned to the browser by `GET /api/rtc/config`. Empty: Google STUN with `ENV=production`, none locally (host candidates only, as before). Each interview logs its candidate types (`local ICE candidates host=… srflx=…`); `python -m app.ice_probe` gathers once and prints them |
| `DEV_BANK` / `DEV_RUBRIC` | `samples/general-bank-v2.json` / `samples/general-rubric.json` | interview content for the dev room and `make mic`. `general-bank-v2.json` has the intro and feedback stages; `general-bank.json` (calibration) and `samples/bank.json` run without them |

## 3. Run

All commands below are from `backend/` unless marked with `make`, which runs from the repo root.

### Tests (no credentials, no network)

```bash
make test                                   # or: .venv/bin/python -m pytest -q
.venv/bin/ruff check app scripts tests
.venv/bin/mypy app scripts
```

### Checkpoint 1 — text-only interview from recorded clips

Feeds WAV answers through the whole loop: Check ∥ Flow, the decision table, background grading, scoring, final analysis. No microphone, speakers or Live session.

```bash
.venv/bin/python -m app.lm.cli run \
  --bank samples/bank.json --rubric samples/rubric.json --clips clips/ --out report.json
```

| Flag | Effect |
|---|---|
| `--out report.json` | also write the JSON to a file |
| `--log-level DEBUG` | log prompts and raw model JSON |
| `--json-only` | drop the timing table |
| `--transcripts dir/` | `<question_id>[-n].txt` transcripts so Check/Flow run on text as in the live path |
| `--check-input`, `--flow-input` | `text` or `audio`, override the settings for comparison runs |

Logs stream to **stderr** with one prefix per actor (`[cli]`, `[brain]`, `[lm]`); each model call logs `start` and `ok`/`fail` with its duration. A timing table follows. **stdout** is only the report JSON: `{"report", "transcript", "timings"}`.

Clips are WAV, 16 kHz, mono, 16-bit, named after question ids in the bank:

| File | Used for |
|---|---|
| `clips/<question_id>.wav` | the answer to that question |
| `clips/<question_id>-2.wav`, `-3.wav`, … | answers to that question's follow-up or clarification rounds |

Question ids in `samples/bank.json`: `rate-limiter`, `idempotent-api`, `db-index`, `caching`, `queue-retries`. Convert a recording with:

```bash
ffmpeg -i answer.m4a -ac 1 -ar 16000 -sample_fmt s16 clips/rate-limiter.wav
```

A question with no clip gets 0.5 s of silence and closes as `no_answer`. The three clips shipped in `clips/` are synthetic tones for smoke runs; replace them. Offline: `LM_FAKE=1 make cli`.

### Checkpoint 2 — spoken interview from the terminal

Local microphone and speakers → Live bridge → Brain. Same `InterviewLoop` the server uses, no frontend, no Supabase. Use headphones.

```bash
make mic
# or, with flags:
.venv/bin/python -m scripts.mic_client --bank samples/bank.json --rubric samples/rubric.json --out report.json
```

| Flag | Effect |
|---|---|
| `--stub` | walk the bank with a scripted brain and **no Flash calls**: tunes the bridge alone (VAD, off-script rate, fidelity, pause length) |
| `--log-level DEBUG` | every Live server message and gate decision |
| `--out report.json` | write the report JSON |

What you see: the greeting and question 1 through your speakers; interleaved `[mic]`, `[live]`, `[brain]`, `[lm]`, `[db]` lines; one `[turn] {...}` JSON line per Live turn with end-of-speech→tool-call ms, Brain ms, off-script count and fidelity (output transcript vs the line the Brain returned); a summary and timing table at the end; the report JSON on stdout. Exit code 0 only on `COMPLETE`.

Quick inactivity test:

```bash
INACTIVITY_WARN_S=10 INACTIVITY_CANCEL_S=20 make mic
```

### Checkpoint 3 — browser dev room

A single plain HTML page served by the backend. Events go over the WebSocket; audio goes over WebRTC (an RTCPeerConnection terminated by aiortc in the backend, AMI-23), so the page needs no playback queue and the server knows when you have heard each line. It skips auth and the database and uses the bank/rubric from `DEV_BANK` / `DEV_RUBRIC`.

```bash
make dev-room                # DEV_ROOM=1 uvicorn ... --port 8000
# open http://localhost:8000/dev
```

**WSL note.** Use the default NAT networking (no `networkingMode=mirrored` in `C:\Users\<you>\.wslconfig`). Windows then forwards `localhost` into WSL and plain `http://localhost:8000/dev` works, including the microphone. Mirrored mode routes loopback through a Windows relay that Windows Defender Firewall blocks for Linux listeners; if you must use it, create `backend/dev-certs/` with `make dev-certs` and `make dev-room` will serve HTTPS on the machine's address instead.

Click **Start** (allows the mic), talk, click **End** to abort. The page shows "Question n of N", the inactivity banner, every event, and the final report JSON. The terminal shows `[ws]`, `[live]`, `[brain]`, `[lm]`. Manual checklist, including a fake-microphone Chrome command: `scripts/dev_room_check.md`.

### Server without the dev room

```bash
.venv/bin/uvicorn app.main:app --reload --port 8000
```

The authenticated `/ws/call` and `/api/*` routes arrive with Track B.

### Dissecting an interview

Every interview (dev room, mic client, CLI) writes three files under `backend/logs/interviews/`:
`<stamp>_<id>.log` (every actor at DEBUG, including per-chunk audio lines), `<stamp>_<id>.summary.json`
(the timing summary: Check ∥ Flow wait avg/median/p90/max, Check, Flow, grading, analysis, Live's
end-of-speech→tool-call, tool-response→first-audio, fidelity, off-script, re-deliveries, per-question
rows) and `<stamp>_<id>.report.json` when it completes. The dev page shows the log path at the
top and the timing table at the end; the terminal prints the same block as `[brain] timings`.

AMI-56 adds the browser's side and more connection detail:
- **`<stamp>_<id>.client.log`:** the page's own log of the interview (socket, ICE, media and room events). The page sends it with `POST /api/client-logs`, whose contract is in IMPLEMENTATION_PLAN.md. Pages outside an interview go to `logs/client/<date>_<user|anon>.log`.
- **`summary.json`:** gains `client`, with the user agent, the WebSocket and WebRTC timings and the client log's name.
- **The terminal:**
  - `[http]` gives one line per request: method, path, status, ms, user, IP, and the error's `detail`.
  - `[ws]` logs connect attempts with origin, user agent and IP; auth results; and every close with its code, duration and ping count.
  - `[rtc]` logs the offer, the candidate types, the ICE, DTLS and connection states, the selected pair, and the first audio frame each way.
  - `[clog]` logs each client log received.
- **On the VM:** `scripts/pull_vm_logs.sh` copies the deployed logs into `backend/logs/vm/`.

## 4. What to check on the first real run

Nothing in the repo has yet touched Vertex AI or Gemini Live; every test runs on fakes. The first run should confirm:

- Vertex accepts the Live config for `LIVE_MODEL` and audio reaches the Flash calls as inline WAV.
- Check's JSON has `reason` before `action` (`propertyOrdering`). If not, switch to the raw dict schema noted in `../tickets/AMI-04.md`.
- Real off-script and fidelity numbers from the `[turn]` lines. If off-script turns stay common after prompt tuning, the spec's fallback is Live as voice only with a local VAD.
- Whether Live says more than "Okay." while `next_line` runs; if so make the tool blocking.

Write what you find under "Live tuning" in `../DECISIONS.md`.

## 5. Layout

```text
app/
  main.py            FastAPI app, logging setup, dev room mount
  config.py          Settings from env / .env
  log.py             get_logger(actor) → "[actor]" prefixed lines
  models.py          Pydantic: bank, rubric, Check/Flow/Grade/Analysis outputs, report
  scoring.py         weighted means and averages (pure functions)
  brain.py           state machine, Check ∥ Flow, decision table, grading, InterviewLoop
  call.py            Call object: queues, answer buffer, inactivity clock, events
  live/              session.py (Live bridge + output gate), tools.py (next_line), prompt.py
  lm/                client.py (timed calls, retries, LM_FAKE), check/flow/grade/analyze, prompts/, cli.py
  routes/            _session.py (shared task group), dev.py (/ws/dev); api.py and call.py come with Track B
  static/dev.html    the dev room page
samples/             bank.json, rubric.json
clips/               your WAV answers for the CLI (git-ignored)
scripts/             mic_client.py, audio_io.py, stub_brain.py, dev_room_check.md
supabase/            migrations (Track B)
tests/               pytest; tests/fakes/ holds the LM and bridge fakes
```

## 6. Troubleshooting

| Symptom | Likely cause |
|---|---|
| `[lm] ... model=fake` and 0 ms timings | `LM_FAKE=1` is set in `.env` or the shell |
| `google.auth` errors at first model call | run `gcloud auth application-default login`; check `GOOGLE_CLOUD_PROJECT` |
| 404 / model not found on a Gemini 3.x Flash model | set `LM_LOCATION=global`; those models 404 on regional endpoints even though the catalog lists them |
| 403 naming a different project | ADC's quota project is stale: `gcloud auth application-default set-quota-project <project>` (needs the Resource Manager API enabled) |
| `sounddevice` import error | install PortAudio and the `mic` extra (section 1) |
| Live hears itself and interrupts | use headphones; the browser page already requests echo cancellation. BUGS.md #14: a turn whose whole transcript is the interviewer's own line is not an answer (no Check or Flow, nothing moves on); a line it cut off is delivered again, at most twice. The log says `echo-only turn`; the summary JSON counts `echo_only_turns` and `echo_redeliveries` |
| `/dev` returns 404 | start with `DEV_ROOM=1` (`make dev-room`) |

## 7. Supabase setup (Track B)

Needed only for the REST routes, the authenticated WebSocket and persistence; the CLI, mic client and dev room run without it.

1. Create a project at supabase.com. In **Project Settings → API Keys** copy the project URL and the **secret key** (`sb_secret_...`) into `backend/.env` as `SUPABASE_URL` and `SUPABASE_SECRET_KEY` (the legacy `service_role` key still works as `SUPABASE_SERVICE_KEY`; Supabase is deprecating it by the end of 2026). Under **JWT signing keys** either leave the project on asymmetric keys (recommended; the backend verifies tokens against `<SUPABASE_URL>/auth/v1/.well-known/jwks.json`, nothing to copy) or, if the project still uses the legacy HS256 secret, copy it as `SUPABASE_JWT_SECRET`. Both paths are accepted at once, so rotating keys needs no code change. Server keys never go to a browser, a log or source control (`../CLAUDE.md` rule 1).
2. Apply the schema in `supabase/migrations/0001_init.sql`, either by pasting it into the **SQL editor** and running it, or with the CLI from `backend/`:
   ```bash
   supabase link --project-ref <your-project-ref>
   supabase db push
   ```
3. Apply `supabase/migrations/0002_shared_starters.sql` the same way (AMI-34). It adds select-only policies so every signed-in user can read rows with `owner_id is null`, and inserts the starter bank (`samples/general-bank-v2.json`) and rubric (`samples/general-rubric.json`) under fixed ids. It is idempotent, so running it twice changes nothing.
4. Apply `supabase/migrations/0003_interview_builder.sql` (AMI-37, data model v3, `docs/wave10-product.md` §2). It renames `interviews` to `sessions` (and `interview_questions` to `session_questions`, `reports.interview_id` to `session_id`), creates `questions`, `interviews` (templates) and `interview_items`, moves every bank into questions plus one interview, keeps the banks as `question_banks_archive` (no policies, no grants for signed-in users: service role only), and adds `profiles` (AMI-36), the session's `opening`/`closing` (AMI-38) and the report's `interview_summary`/`progress`/`deltas` (AMI-41). It runs once, in one transaction. `scripts/check_migrations.sh` applies 0001–0003 to a throwaway local Postgres with seed data and runs the RLS, constraint and cascade checks; it needs no network.
5. Apply `supabase/migrations/0004_merge_select_policies.sql`: it merges the owner and starter select policies of questions, interviews and rubrics into one each (Supabase's performance advisor); idempotent.
6. Apply `supabase/migrations/0005_link_legacy_sessions.sql` (AMI-44): it sets `interview_id` on sessions made before templates, from the snapshot title (the user's own interview of that title, else the starter of that title, only when exactly one matches); idempotent.
7. Apply `supabase/migrations/0006_residency_starters.sql` (AMI-46): it adds the owner-approved US residency starters from `docs/content/residency-starters.md` (one rubric "Residency interview", 44 questions, 8 interviews; `owner_id` null), found by title or question text, so a second run inserts nothing. They sort after "General interview" in the newest-first lists. `scripts/check_migrations.sh` applies it twice and runs `supabase/tests/30_checks_0006.sql`.
8. Apply `supabase/migrations/0007_img_question_bank.sql` (AMI-62) after 0006: it adds the IMG question bank from `docs/content/img-question-bank.md` (197 starter questions, each tagged `residency`, `img` and a theme, with 3 key points) and six "IMG residency: …" interviews of 6 questions on the "Residency interview" rubric. 0006's IMG interview is unchanged. Idempotent like 0006; `scripts/check_migrations.sh` applies it twice and runs `supabase/tests/40_checks_0007.sql`.
9. Apply `supabase/migrations/0008_interview_types.sql` (AMI-64) after 0007, in one transaction. It appends the interview-type tags (`pd-interview`, `resident-interview`, `faculty-interview`, `chair-interview`) to the 241 residency starter questions and the 14 residency starter interviews, by the rule in `docs/content/interview-types.md`. It changes no text or key points. It also adds the IMG Residency Template: four interviews tagged `img-residency-template` (PD, resident, faculty and chair, with 6 questions each). And it creates the read-only `ask_questions` table (66 questions a candidate can ask, RLS select-only for signed-in users) behind `GET /api/ask-questions`. It is idempotent and raises unless 0006 and 0007 are in; `scripts/check_migrations.sh` applies it twice and runs `supabase/tests/50_checks_0008.sql`.
10. Enable **Email** auth under Authentication → Providers so the frontend can sign users in.

What the migration creates: the five tables from the architecture document; status, range and jsonb-shape check constraints; composite indexes matching every policy and list query; and row-level security written to Supabase's best-practice shape (one policy per operation, `to authenticated`, `(select auth.uid())`, `with check` on updates): signed-in users manage only their own banks and rubrics and can read only their own interviews, questions and reports; only the backend (service role, bypasses RLS) writes interviews, questions and reports. List endpoints are bounded (`?limit=`, max 200; `GET /api/questions` up to 1000, so one call returns the whole library, AMI-63) and page by keyset (`?before=`).

`app/db.py` is the only module that talks to Supabase. It creates its client lazily on first use and raises `DbNotConfigured` if the two variables are empty.

## 8. REST and the real WebSocket (Track B)

With `SUPABASE_URL`, `SUPABASE_SERVICE_KEY` and `SUPABASE_JWT_SECRET` set, the server exposes:

- The API is `docs/wave10-product.md` §2 (AMI-37). Every route needs `Authorization: Bearer <Supabase access token>`; without Supabase configured they answer 503. Starter rows (`owner_id is null`) are listed with `shared: true` and are read-only (PATCH and DELETE answer 403).
  - `GET/POST /api/questions` (`?tag=&q=&limit=&before=`), `PATCH/DELETE /api/questions/{id}` (409 `{"detail":"question_in_use","interviews":[ids]}`), `POST /api/questions/import` (a list, or an old bank JSON).
  - `GET/POST /api/interviews` (`?tag=`; rows carry `question_ids`, `question_count`, `rubric_title`, `attempts`), `GET/PATCH/DELETE /api/interviews/{id}` (GET expands `questions`), `GET /api/interviews/{id}/progress`.
  - `GET/POST /api/rubrics`, `PATCH /api/rubrics/{id}` (replace the content), `DELETE /api/rubrics/{id}` (409 `rubric_in_use`).
  - `POST /api/sessions {interview_id, rubric_edits?}` → `{id}` (422 `name_required`), `GET /api/sessions?interview_id=&limit=&before=`, `GET /api/sessions/{id}`, `/questions`, `/report`.
- `ws://localhost:8000/ws/call`: first frame `{"event":"auth","session_id":...,"token":...}` (`interview_id` is still accepted as an alias), then the same protocol as `/ws/dev` (WebRTC `offer`/`answer`/`ice`, `progress`, `state`, `say`, `inactivity_warning`, `timings`, `ended`). Close codes: 4401 auth failure, 4409 interview not IN_PROGRESS, 4422 the account has no name (nothing is started), 1011 internal error, 1000 normal end. The dev room's `/ws/dev` starts only after `{"event":"hello","name":...}` with 1–60 characters; an `offer` before it, or no name within 30 s, closes 4422.

## 9. Calibration set (`make calibrate`)

`../calibration/` holds 13 synthesized answer clips (Gemini TTS, 16 kHz mono WAV, ~4 min total) with
expected per-criterion score ranges in `expected.json`: 8 on the general bank, 5 on the backend bank,
spanning strong, adequate, weak, wrong, off-topic and "I don't know" answers. `make calibrate`
re-grades every clip with the real model at temperature 0 and fails if any score leaves its range,
and checks Check's relevance/action on the off-topic and "I don't know" clips. It costs real model
calls (~13 grading + 3 Check calls, about 3 minutes), so it is owner only:
`make calibrate ALLOW_REAL_MODEL_CALLS=1` (it refuses to start without the flag). It never runs
under `make test`; the always-on `test_spec_*` tests only validate the files.

Run it after every change under `app/lm/prompts/` or a model switch, and re-anchor if the prompt
intentionally changes scoring. To add a clip: append an entry to `expected.json` (`file`,
`question_id`, `bank`, `rubric`, `voice`, `text`, optional `relevant`/`action`), synthesize it with
`.venv/bin/python -m scripts.make_calibration_clips --only <file>`, grade it once to anchor, and set
`ranges` to anchor ±1. Scripts for every clip are in `../calibration/scripts.md`.

## Interview stages (AMI-30)

Banks with an `intro` block (`samples/general-bank-v2.json`) run three stages, designed in `../docs/interview-stages.md`: the intro builds the candidate profile (intro-v1, up to `max_followups` short questions, not graded); the questions use check-v3 and flow-v4.1, which see the profile and one note per earlier answer; after the closing line the inactivity clock stops, grading and the final analysis (analyze-v2) finish in the background, the backend sends Live `[feedback ready]`, and the spoken feedback ("Your overall score is X out of 5. ..." with the score computed by the backend) ends the interview. The client receives `{event:"stage", stage: "intro" | "questions" | "feedback"}`. The candidate's name comes from the account (`user_metadata.full_name`) or the dev room's name field; the intro asks for it only when neither exists. Banks without `intro` run exactly as before.

**Judging Flow wording without a live interview.** `make flow-replay LOGS="logs/interviews/a.log logs/interviews/b.log" ARGS="--name Hussain -n 2"` rebuilds each recorded interview's profile (intro-v1) and notes (check-v3) from its transcripts, renders the current Flow prompt (`FLOW_PROMPT`, default flow-v4.1) for every transition with the current code and prints the line spoken in the log next to the new lines and the detail each one anchored to. Real model calls, so it is owner only: add `ALLOW_REAL_MODEL_CALLS=1` (it refuses to start without it, also when run directly).
