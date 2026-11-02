# Port plan: the Python backend to Go (AMI-60)

This is the map the Manager files the later tickets from. Phase 1 (AMI-60) is done: the media
path behind a protocol-identical dev room. This document covers the rest.

**Sizes** are lines of Python in `backend/app/`. **Risk** is how likely the port changes
behaviour the owner or the frontend can see: **L**ow, **M**edium or **H**igh. **Tests to port**
names `backend/tests/` files and their test counts. All 508 Python tests are accounted for in
the phases below.

## 1. Module map

### Already in Go (phase 1)

| Python module | Lines | Go package | State | What is not one-to-one |
|---|---|---|---|---|
| `rtc.py` | 379 | `internal/rtc` | Done | pion instead of aiortc; see "Media path differences" below |
| `call.py` | 450 | `internal/call` | Done | One mutex instead of the single asyncio thread. `MicToLive` does the bridge's four per-chunk accountings under one lock. `ConnInfo` uses -1 for "not yet" |
| `netconfig.py` | 179 | `internal/netconfig` | ICE parsing done | `CORS_ORIGINS` parsing and `startup_checks` arrive with the REST API (phase 5). The startup lines are already in `internal/server` |
| `slots.py` | 52 | `internal/server` (`Slots`) | Done | A mutex instead of "no await between check and count" |
| `routes/dev.py` | 135 | `internal/server` | Done, minus the Brain | The `report` event carries a placeholder report until phase 4 |
| `routes/_session.py` | 208 | `internal/server` (`runSession`, `reader`, `writer`) | Done | Goroutines and a context instead of a TaskGroup |
| `live/tools.py` | 51 | `internal/live` | Done | – |
| `live/prompt.py` | 71 | `internal/live` | Done, text verbatim | – |
| `live/session.py` | 976 | `internal/live` (Bridge), `internal/live/vertex` | Output gate, ack turns, carry, off-script re-prompt, interruptions, reconnect with handle, timings: done. **AMI-31 transcript gate, fidelity, short-line and "carried after an ack" rules: phase 2** | `receive()` re-entry per turn is a plain read loop. Python's per-chunk `gate: forward` DEBUG line is gone (the turn line has the totals) |
| `log.py` | 60 | `internal/logx` | Done, same line format | No logging module: an interview's loggers are bound to its file explicitly, or through the context (`logx.FromContext`) |
| `interview_log.py` | 123 | `internal/logx` (`Interview`) | Done | – |
| `lm/prompts/persona.py` | 33 | `internal/live` (`WithPersona`) | The voice-prompt part done | Moves to the prompts package in phase 3 |

### To port

| Python module | Lines | Go package | Risk | What is not one-to-one | Tests to port |
|---|---|---|---|---|---|
| `brain.py` (Brain) | ~1,500 | `internal/brain` | **H** | Check ∥ Flow become goroutines with a shared deadline (`DECISION_DEADLINE_S`), and speculative Flow a cancellable goroutine. Background grading becomes a worker per interview bounded by `GRADE_TIMEOUT_S`. Every `difflib`, `round()` and f-string format must be reproduced exactly (section 5) | `test_brain` 19, `test_stages` 28, `test_feedback_stage` 23, `test_split_answer` 12, `test_transcript_first` 13, `test_flow_context` 13, `test_flow_v41` 6, `test_echo_guard` 7, `test_echo_only` 4, `test_analysis_timeout` 9, `test_persona` 8 |
| `brain.py` (InterviewLoop) | ~750 | `internal/interview` | M | Phase 1 has the loop's skeleton (clock, deadlines, state-driven `next_line`, commit on SpeechStarted, the feedback stage, re-prompts). Still to add: echo-only turns, nudge corner cases, the analysis retry, `_end_in_feedback_stage` with a real analysis | `test_interview_loop` 26, `test_ack_turns` 13, `test_done_answering` 5, `test_dev_room` 4, `test_dev_name` 4 (ported) |
| `live/session.py` (rest) | ~400 | `internal/live` | **H** | The transcript gate's verdicts use `difflib.SequenceMatcher.ratio()`; a port that differs in one ratio changes which audio reaches the candidate | `test_live_session` 36 (14 ported in spirit), `test_transcript_gate` 13, `test_live_latency` 6 |
| `lm/client.py` | 444 | `internal/lm` | **H** | google-genai Python → Go: the response schema (pydantic → Schema), `thinking_budget`, usage tokens, how a 429 shows up. Must keep: timeout, retries, 429 backoff with jitter, the fallback model, start/ok/fail timing lines, `LM_FAKE` | `test_lm_client` 13, `test_gcp` 4 |
| `lm/check.py`, `flow.py`, `grade.py`, `intro.py`, `opening.py`, `analyze.py` | 124+218+98+28+68+203 | `internal/lm` | M | Input assembly per prompt version (`CHECK_INPUT`, `FLOW_INPUT`, v2-v5 prompts) | `test_lm_modules` 11, `test_flow_replay` 3 |
| `lm/prompts/*.py` | 818 | `internal/lm/prompts` | L | Text verbatim; Go raw strings, with a test that each equals the Python text byte for byte | the golden prompt files (section 3) |
| `models.py` | 545 | `internal/models` | M | pydantic validation (evidence quotes dropped when not in the transcript, unique ids, weight > 0) becomes `Validate()` methods. Loading v1/v3/v4 reports with defaults needs explicit code | `test_models` 10, `test_report_v4` 11 |
| `interview_model.py` | 290 | `internal/models` | M | Session snapshot shapes (jsonb) | `test_interview_model` 7 |
| `scoring.py` | 51 | `internal/scoring` | L | float64; empty sets explicit | `test_scoring` 7 |
| `delivery.py`, `practise.py`, `progress.py`, `tracks.py` | 86+60+187+237 | `internal/report` | M | All arithmetic in code, rounding as Python's `round()` | `test_progress` 8, `test_tracks` 10, `test_report_tracking` 8 |
| `timings.py` | 249 | `internal/interview` (`timings.go`) | L | Phase 1 has the summary keys and `_stats`; the Brain's decision rows come in phase 4 | `test_latency_report` 4 |
| `db.py` | 556 | `internal/db` | M | supabase-py → a typed PostgREST client on net/http (section 4) | `test_db` 6, `test_migration` 4, `test_residency_starters` 5 |
| `auth.py` | 133 | `internal/auth` | M | PyJWT → golang-jwt v5 with a JWKS cache (section 4) | `test_auth` 12 |
| `routes/api.py`, `routes/deps.py` | 583+43 | `internal/api` | M | FastAPI → net/http (Go 1.22 patterns). The `{"detail": …}` errors, 422 bodies and status codes must match what the frontend reads | `test_api` 15, `test_wave9_api` 4, `test_rubric_edits` 4 |
| `routes/call.py` | 221 | `internal/server` (`/ws/call`) | M | Auth as the first frame, 4401/4409/1011/4429, DbHooks | `test_ws_call` 10, `test_slots` 9, `test_connection_logs` 5 |
| `routes/client_logs.py`, `clientlog.py` | 133+161 | `internal/clientlog` | L | Sanitising and redaction regexes ported verbatim | `test_client_logs` 15 |
| `http_log.py` | 97 | `internal/server` (middleware) | L | – | in `test_connection_logs` |
| `hooks.py` | 70 | `internal/interview` (`Hooks`) | L | Phase 1 has the interface and the dev hooks | – |
| `config.py` | 143 | `internal/config` | L | Phase 1 reads what it uses. The rest, and `.env` loading (pydantic reads `backend/.env`), come with phase 3 | `test_scaffold` 4 |
| `gcp.py` | 112 | `internal/gcp` | L | `cloud.google.com/go/auth/credentials.DetectDefault`, warmed once and shared by Flash and Live | `test_gcp` 4 |
| `main.py` | 85 | `cmd/server` | L | CORS, `/docs` off in production (Go has none), the warm-up call | `test_deploy` 20 (the netconfig and startup parts) |
| `ice_probe.py` | 48 | `cmd/iceprobe` | L | pion gathering with ICE_SERVERS | in `test_deploy` |
| `rubric_edits.py`, `starters.py` | 43+8 | `internal/api` | L | – | `test_rubric_edits` 4 |
| `lm/cli.py` | 202 | `cmd/cli` | L | The `make cli` runner (owner only: real calls) | `test_cli` 5, `test_calibration` 6, `test_audio_io` 6, `test_general_samples` 2 |

The `scripts/` (mic client, replays, latency report) follow the modules they drive. QA's
`tests/load/` needs no change: `cmd/loadserver` stands in for `tests/load/server.py`.

## 2. Keeping the frontend contract identical

The frontend never learns which backend it talks to. Three layers keep it that way:

1. **The WebSocket protocol is already the same** (phase 1): the events, their key order, the
   close codes, `ping`, `hello`/`offer`/`answer`/`ice`, and server-side `playback_done`. Two
   tests check it: QA's harness (the aiortc client) and `internal/server`'s end-to-end test (a
   pion "browser").
2. **Golden JSON for REST.** Each route in Shared Contracts gets recorded responses from the
   Python backend, with the fake LM and `tests/fakes/supabase.py`, into
   `backend-go/testdata/golden/`. The Go handler must produce the same JSON: the same keys and
   types, with values compared after masking ids and timestamps. The error bodies are part of
   the goldens: `{"detail": "..."}` and FastAPI's 422 list shape.
3. **The suites that already exist run unchanged against Go:** the frontend's unit tests, QA's
   Playwright e2e (owner-run, real Live) and the load harness.

Things to watch:
- FastAPI's trailing-slash redirects;
- `Cache-Control: no-store` on `/api/rtc/config`;
- the `Retry-After` on 429;
- CORS preflights for the Pages origin;
- `X-Forwarded-For` from Caddy, trusted from 127.0.0.1 only, as uvicorn is configured.

## 3. The LM client (CLAUDE.md rule 4)

`internal/lm` is the only code that calls Gemini Flash. It must keep everything
`app/lm/client.py` does:

- **One call** is `GenerateContent` with a JSON response schema. Its options are temperature,
  `thinking_budget` (`LIVE_THINKING_BUDGET` for Check and Flow), the model and the location
  (`LM_LOCATION`, often `global`).
- **Every attempt has a timeout:** `LM_TIMEOUT_S`, with `GRADE_TIMEOUT_S` and
  `ANALYSIS_TIMEOUT_S` for those calls, through `context.WithTimeout`.
- **Retries:** `retries=2` by default.
- **429 handling:** exponential backoff with jitter (`LM_RATE_LIMIT_*`), only while the deadline
  leaves room. The fallback model (`LM_FALLBACK_MODEL`) is off by default.
- **Timing lines:** the `[lm]` start, ok and fail lines with the attempt, schema name, temperature,
  audio seconds, thinking budget, timeout and tokens. `call_timed` returns `LMTiming`.
- **Audio:** raw PCM is wrapped as WAV (`audio/wav`).
- **`LM_FAKE=1`** answers from a Go port of `tests/fakes/lm.py` (queues per schema, delays,
  defaults). The dev room's scripted lines in phase 1 are that fake's defaults already.
- **The warm-up call** at startup.

**The test that matters:** the request each prompt sends must be byte-identical to the Python
SDK's. The schema conversion differs between the two SDKs, and a different schema can change
the model's answers.
- Record the Python request bodies through a fake transport (no Vertex), one per schema and
  prompt version, into goldens.
- Assert that the Go client sends the same JSON.
- Agents need no real call for this. The owner's calibration run (`make calibrate`) confirms
  the outputs after the switch.

## 4. Supabase

- **Data:** PostgREST over HTTPS with the server key (`SUPABASE_SECRET_KEY`, or the legacy
  `SUPABASE_SERVICE_KEY`), as supabase-py does.
  - It is a small typed client on net/http: `select=cols`, `eq`/`is`/`in`/`lt` filters, `order`,
    `limit`, `Prefer: return=representation`, upsert by `on_conflict`.
  - It keeps the same queries, the service-role semantics (every query applies the policies'
    rules itself), the same secret and the same deployment.
  - A direct Postgres pool (pgx) would be faster and transactional. But it needs the database
    password and the pooler host on the VM, a new secret, so it is left for later.
- **JWT:** golang-jwt v5.
  - ES256 and RS256 through the JWKS at `<SUPABASE_URL>/auth/v1/.well-known/jwks.json`, cached
    for 10 minutes and refreshed on an unknown `kid` (MicahParks/keyfunc v3, or about 60 lines).
  - HS256 through the legacy secret.
  - Audience `authenticated` and leeway `JWT_LEEWAY_S`, as `auth.py`.
- **Migrations** stay SQL files under `backend/supabase/migrations/`, applied by the Manager as
  today. The Go code reads the same tables.
- **Tests:** a fake PostgREST server (`httptest`) that answers like `tests/fakes/supabase.py`.
  `test_db`'s and `test_api`'s cases run against it.

## 5. Behaviour that needs an exact port

These make the same input give a different decision if they are ported loosely:

- **`difflib.SequenceMatcher.ratio()`.** The transcript gate, fidelity, echo detection and the
  short-line rules use it. Use a faithful port, including the autojunk heuristic for sequences
  over 200 items: github.com/pmezard/go-difflib is one, or port the ~150 lines. Then
  cross-check it against Python on the recorded production transcripts under
  `backend/logs/interviews/`.
- **Python's `round()`** (half to even) and `%.0f` / `%.1f` / `:.2f` formatting in the log lines
  and the summary. `math.RoundToEven` covers it; `internal/interview` `Stats` already matches
  `_stats`.
- **`str.split()` / `str.strip()` / `str.lower()`, and the regexes in `_norm`, `_placeholder` and
  `_SENTENCE`.** Go's `strings.Fields` and RE2 match them for these patterns. Each still gets a
  table test with the Python results as goldens.
- **Name handling:** `first_name`, and `valid_name` counting characters rather than bytes
  (ported).

## 6. Media path differences (phase 1, measured)

What pion and libopus do differently from aiortc and PyAV, none of it visible in the client
protocol:

- **The SDP answer** is pion's: different ufrag/pwd style, `opus/48000/2` only, and no
  `ssrc-audio-level` extension. aiortc offered and computed it per packet; nothing in a 1:1
  browser call uses it.
- **Interceptors:** RTCP sender and receiver reports only. No NACK, TWCC or stats, as aiortc does
  for audio.
- **Opus out:** mono at 48 kbps from 24 kHz input (libopus resamples internally). aiortc
  resampled to 48 kHz and encoded stereo at 96 kbps. Same 20 ms frames on a 48 kHz RTP clock,
  and the same audible band (up to 12 kHz, the source's limit).
- **Opus in:** decoded straight to 16 kHz by libopus, with no separate resampler. Every chunk is
  640 bytes; aiortc's resampler gave a short first chunk (608 bytes). RMS values agree to about
  the third decimal.
- **No jitter buffer or PLC on the inbound track:** packets are decoded in arrival order, as they
  come. On the internet path (about 4% loss to the VM), Opus in-band FEC or PLC could fill the
  20 ms holes. That is a possible improvement, not parity.
- **ICE:** pion gathers in about 30 ms here; aiortc took 5 s on this machine because one
  interface's STUN query timed out. mDNS candidates from browsers are resolved (pion's
  QueryOnly mode).
- **Pacing:** one goroutine per interview sends a frame every 20 ms against an absolute clock,
  catching up after a stall as aiortc's `recv` does.

## 7. Phases

Points use the plan's scale (AMI-60 was 8).

| Phase | Ticket scope | Python modules | Tests to port | Est. | Risk |
|---|---|---|---|---|---|
| 1 (AMI-60) | Done: the media path, the dev room, the fake and Vertex Live, measured | rtc, call, netconfig (ICE), slots, routes/dev, routes/_session, live (gate), log, interview_log | 68 Go tests written | 8 | – |
| 2 | Live bridge parity: AMI-31 transcript gate, fidelity, short-line and ack rules, echo guard hooks, `go_away`. An exact SequenceMatcher with goldens from the production logs | live/session.py (rest) | `test_live_session`, `test_transcript_gate`, `test_ack_turns`, `test_live_latency`, `test_done_answering` (73) | 5 | H |
| 3 | The LM layer: `internal/lm` (client, fake, prompts verbatim, Check/Flow/grade/intro/opening/analyze), models with validation, scoring, gcp credentials, the rest of config, with request goldens recorded from Python | lm/*, models, interview_model, scoring, gcp, config | `test_lm_client`, `test_lm_modules`, `test_models`, `test_report_v4`, `test_interview_model`, `test_scoring`, `test_gcp`, `test_scaffold`, `test_flow_replay` (70) | 8 | H |
| 4 | The Brain and the full InterviewLoop: the state machine, Check ∥ Flow with the deadline, speculative Flow, the intro and feedback stages, background grading, the analysis and its retry, echo handling. The dev room then runs the real Brain on the fake LM | brain.py, timings, hooks, delivery | `test_brain`, `test_stages`, `test_feedback_stage`, `test_split_answer`, `test_transcript_first`, `test_flow_context`, `test_flow_v41`, `test_echo_guard`, `test_echo_only`, `test_analysis_timeout`, `test_interview_loop`, `test_persona`, `test_latency_report` (172) | 13 | H |
| 5 | Accounts and data: auth (JWT and JWKS), db (PostgREST), the REST API with REST goldens, `/ws/call`, client logs, `[http]` logs, CORS, startup checks; progress, tracks, practise, rubric edits | auth, db, routes/api, routes/deps, routes/call, routes/client_logs, clientlog, http_log, progress, tracks, practise, rubric_edits, starters, netconfig (CORS), main | `test_auth`, `test_db`, `test_api`, `test_wave9_api`, `test_ws_call`, `test_slots`, `test_connection_logs`, `test_client_logs`, `test_progress`, `test_tracks`, `test_report_tracking`, `test_rubric_edits`, `test_migration`, `test_residency_starters`, `test_deploy` (135) | 13 | M |
| 6 | Tools and cutover: the CLI, the mic client and ice probe, the replays and latency report, the Docker image and compose change. Then the owner's real e2e and calibration, a load test on the VM, and the switch with a rollback plan | lm/cli, ice_probe, scripts/* | `test_cli`, `test_calibration`, `test_audio_io`, `test_general_samples` (19) | 8 | M |

**Total for phases 2-6: 47 points.** The test counts add to 469 of the 508 Python tests. The other
39 cover what phase 1 ported (`test_call`, `test_rtc`, `test_cpu_paths`, `test_dev_room`,
`test_dev_name`, `test_interview_log`, `test_live_tools`), and phase 1's Go tests cover those
behaviours.

**Order and parallel work:**
- 2 and 3 are independent of each other and can run in parallel; 4 needs both; 5 can start
  alongside 4, since it needs only 3's models.
- From phase 3 on, the Go server can run the real stack behind the dev room.
- The owner switches production only after phase 6's real-stack e2e and VM load test.

**Rule 8 throughout:** every phase's tests use fakes (fake LM, fake PostgREST, fake Live
transport). The commands that call Gemini (`make cli`, `make calibrate`, the e2e, replays) are
handed to the owner with each ticket.
