# AMI Implementation Plan — AI Mock Interviewer

Tracking is local (no Jira/Confluence). Ticket keys are `AMI-NN`; each ticket is a self-contained file in `tickets/`. Update the status tables here as tickets complete.

## Summary

| Metric | Value |
|--------|-------|
| **Epic** | AMI — AI Mock Interviewer (overview: `ai-mock-interviewer-build-2.md`) |
| **Total Tickets** | 41 |
| **Total Story Points** | 162 |
| **Overall Complexity** | High (real-time audio, Gemini Live tool-calling, output gate, parallel model calls) |
| **Execution Waves** | 8 executed (see Parallel Execution Strategy); AMI-26 pending the owner's next test round |
| **Key Dependencies** | Models (AMI-03) gate all `lm/` work; the Live bridge (AMI-09) gates the WebSocket route and the Brain wiring; REST + persistence (AMI-16) gates the setup/report pages and the e2e suite |

---

## Completion Status

| Ticket | Status | Completed Date | Notes |
|--------|--------|----------------|-------|
| [AMI-01](tickets/AMI-01.md) | Done | 2026-10-22 | tests green, ruff + mypy clean |
| [AMI-02](tickets/AMI-02.md) | Done | 2026-10-22 | SvelteKit 3 / Svelte 5; env via src/env.ts + $app/env/public; npm check/lint/test green |
| [AMI-03](tickets/AMI-03.md) | Done | 2026-10-22 | tests green, ruff + mypy clean |
| [AMI-04](tickets/AMI-04.md) | Done | 2026-10-22 | tests green, ruff + mypy clean |
| [AMI-05](tickets/AMI-05.md) | Done | 2026-10-22 | tests green, ruff + mypy clean |
| [AMI-06](tickets/AMI-06.md) | Done | 2026-10-22 | tests green, ruff + mypy clean |
| [AMI-07](tickets/AMI-07.md) | Done | 2026-10-22 | tests green, ruff + mypy clean |
| [AMI-08](tickets/AMI-08.md) | Done | 2026-10-22 | - |
| [AMI-09](tickets/AMI-09.md) | Done | 2026-10-22 | - |
| [AMI-10](tickets/AMI-10.md) | Done | 2026-10-22 | - |
| [AMI-11](tickets/AMI-11.md) | Done | 2026-10-23 | /ws/call: auth frame, 4401/4409/1011, shared run_session + DbHooks |
| [AMI-12](tickets/AMI-12.md) | Done | 2026-10-23 | `src/lib/rtc.ts` (WebRTC) replaces the worklet/playback queue per AMI-23 |
| [AMI-13](tickets/AMI-13.md) | Done | 2026-10-23 | `ws.ts`, `room.ts` reducer, room page; developed against `/ws/dev` until AMI-11 lands |
| [AMI-14](tickets/AMI-14.md) | Done | 2026-10-22 | - |
| [AMI-15](tickets/AMI-15.md) | Done | 2026-10-22 | migration + RLS, db.py, fake client; 8 tests |
| [AMI-16](tickets/AMI-16.md) | Done | 2026-10-23 | REST under /api, rubric_edits diff, DbHooks, CORS, 503 when Supabase unset |
| [AMI-17](tickets/AMI-17.md) | Done | 2026-10-23 | npm check/lint/test green |
| [AMI-18](tickets/AMI-18.md) | Done | 2026-10-23 | npm check/lint/test green |
| [AMI-19](tickets/AMI-19.md) | Done | 2026-10-23 | 5/5 specs green against the real stack (WebRTC room, /ws/call, Supabase, Live); bugs filed in tests/e2e/BUGS.md: #2 high frontend DataCloneError **fixed** 2026-10-23 (UI start path green); #3 high nudge swallows an answer **fixed**; #1 medium JWT iat leeway **fixed**; #4 high split answer loses the line → AMI-27 |
| [AMI-20](tickets/AMI-20.md) | Done | 2026-10-23 | 13 TTS clips, ranges anchored at temp 0; `make calibrate` green |
| [AMI-21](tickets/AMI-21.md) | Done | 2026-10-23 | DoD walk all PASS (make test, make cli, make dev + real browser interview, make e2e 5/5 headed, make calibrate 19/19); QA signed off in QA_REPORT.md |
| [AMI-22](tickets/AMI-22.md) | Done | 2026-10-22 | plus follow-ups from real runs: receive-loop, gate approval carry, playback_done, state/say/audio debug lines, buffer scope, state-driven next_line, warm-up, per-interview logs + timings, decision deadline (all in DECISIONS.md) |
| [AMI-23](tickets/AMI-23.md) | Done | 2026-10-22 | aiortc transport, server-side playback_done; verified on real Live with a Python WebRTC probe |
| [AMI-24](tickets/AMI-24.md) | Done | 2026-10-23 | docs/latency-report.md; top lever: thinking budget 0 (text Check 2.6 → 1.4 s p50) |
| [AMI-26](tickets/AMI-26.md) | Done | 2026-10-23 | thinking budget 0 on Check/Flow, token usage per call and run config in summaries, transcript-mode Check calibration (13/13 action agreement), VAD A/B documented, 3.7-flash warning; decision wait 4.3/6.8 s → 2.7/3.3 s p50/p90 on real Live |
| [AMI-28](tickets/AMI-28.md) | Done | 2026-10-23 | fresh Flow per answer (waited for only on move_on), live transcripts as earlier answers, clean asked text, flow-v3-text; real Live: 2 of 4 transitions build on earlier answers (was 0 of 4) |
| [AMI-29](tests/e2e/BUGS.md) | Done | 2026-10-23 | acknowledgement turns no longer end SAYING, start the clock or commit; real-Live fast-talker runs: 0 interruptions, fidelity 1.00 on every line (was 0.13/0.35 with a cut line); Flow acknowledgement held to 4 words |
| [AMI-30](tickets/AMI-30.md) | Done | 2026-10-23 | intro/questions/feedback stages, profile + notes, voice-v2/intro-v1/check-v3/flow-v4/analyze-v2 verbatim; replay table on the owner's logs for the owner to judge; smoke: name in greeting, End→ended 203 ms, feedback stage reached and spoken; calibrate 20/20 |
| [AMI-31](tests/e2e/BUGS.md) | Done | 2026-10-24 | gate holds the line's first audio until Live's transcript matches `say` (placeholders and mismatches dropped, turn → #8 re-prompt); transcript arrived with the first audio in 342/344 logged turns (2 at 1.6–1.7 s, 1 none, all real lines), so `LIVE_GATE_HOLD_MS=300`; duplicates while THINKING get the same say (placeholder after an empty say 4/16 vs 1/16, no double rendering in 16); eos metric counts once per utterance; fake LM only, real-Live re-check pending |
| [AMI-32](tickets/AMI-32.md) | Done | 2026-10-24 | mandatory candidate name: API 422, socket 4422, dev room field required (owner). **Frontend part Done 2026-10-24** (4422 screen, 422 → name prompt, name ≤ 60). **Backend Done 2026-10-24**: `POST /api/interviews` 422 `name_required`; `/ws/call` 4422 before anything starts; `/ws/dev` starts only after a 1–60 char `hello.name` (offer first or 30 s → 4422); dev.html Start disabled until the name is filled; intro-sourced names removed. e2e guard spec is QA's |
| [AMI-33](tickets/AMI-33.md) | Done | 2026-10-24 | staged bank format (intro block) accepted and shown in the app; validator mirrors backend/app/models.py, v2 sample as fixture |
| [AMI-34](tickets/AMI-34.md) | Done |  2026-10-24 |  migration 0002 applied to Supabase via the connector at the owner's request; starter bank + rubric present, two select policies verified |
| [AMI-35](tickets/AMI-35.md) | Done | 2026-10-24 | interview history on the home page. **Frontend part Done 2026-10-24** (reads `overall_score` when present). **Backend Done 2026-10-24**: list rows carry `overall_score` (null without a report) from one `reports` query per page, plus the bank `title` |
| [AMI-36](tickets/AMI-36.md) | Done (0003 applied 2026-10-25) | 2026-10-24 | accounts: full sign-up, profile, check-email page, loaders. **Frontend part Done 2026-10-24** (sign-up fields + inline errors, spinners, /signup/check-email, /auth/confirmed, /profile/complete gate, profiles via supabase-js under RLS); backend + migration pending **Backend Done 2026-10-24**: `profiles` + own-row RLS in 0003; `POST /sessions` 422 `profile_required`; greeting by `user_metadata.first_name` |
| [AMI-37](tickets/AMI-37.md) | Done (0003 applied 2026-10-25) | 2026-10-24 | data model v3: question library, interview templates, sessions (migration 0003). Backend: `backend/supabase/migrations/0003_interview_builder.sql` (renames, new tables, bank → questions + interview move with a completeness check, RLS, indexes; profiles, session opening/closing and report summary/progress/deltas columns for AMI-36/38/41), tested on a local Postgres 14 with `backend/scripts/check_migrations.sh`; db.py and the full §2 API; Brain from the session snapshot (no intro, feedback kept); `/ws/call` auth with `session_id` (`interview_id` alias). Manager applies the migration |
| [AMI-38](tickets/AMI-38.md) | Done (0003 applied 2026-10-25) | 2026-10-24 | interviewer persona in every prompt; persona-written opening and closing **Backend Done 2026-10-24**: voice-v3, check-v4, flow-v5, opening-v1, analyze-v3 under the persona layer; question categories for Check, Flow and grading (grading unchanged for untagged questions); opening/closing written at `POST /sessions` with template fallback; docs/interview-stages.md §6. Calibration's Check assertions need an owner run |
| [AMI-39](tickets/AMI-39.md) | Done | 2026-10-24 | builder UI: /questions (CRUD, in-use warning, tags, search + tag chips, JSON import incl. old banks), /interviews list + builder (persona-first, pick/reorder questions, rubric, tags) + interview page (Start, attempts, duplicate starters), /rubrics forms with PATCH; sessions at /sessions/[id]/room and /report; /banks and the old session endpoints removed from the app |
| [AMI-40](tickets/AMI-40.md) | Done | 2026-10-24 | interview room: Google Meet / micro1 layout, Done answering, self-view. **Frontend part Done 2026-10-24** (pre-join, orb, caption, Recording + Continue, self-view, control bar, `done_answering`, `session_id` auth); backend done_answering pending **Backend Done 2026-10-24**: `done_answering` → Live `audio_stream_end=True` after the queued audio, listening only, logged and counted; dev-room button. To be verified by the owner on real Live |
| [AMI-41](tickets/AMI-41.md) | Done (0003 applied 2026-10-25) | 2026-10-24 | analysis: interview summary and progression across attempts. **Frontend part Done 2026-10-24** (summary first on the report, "Your progress on this interview": overall line chart + per-criterion small multiples, deltas, progress text, table view; attempts list on the interview page); backend analyze-v3 pending **Backend Done 2026-10-24**: analyze-v3 `interview_summary` + `progress`, last 3 earlier attempts in the input, deltas in code, stored on the report and returned at the top level; `GET /interviews/{id}/progress` |
| [AMI-42](tickets/AMI-42.md) | Done | 2026-10-25 | frontend redesign to the approved prototype (docs/design/redesign.md): Linear app shell + pages, tag pills that filter, "question first" room, Before you start; removes Done answering, Recording pill, captions, Orb. **Frontend Done 2026-10-25**: all pages rebuilt to the boards (Geist, tokens, Linear shell with Analysis), pill filters with `?tag=`, question-first room plus Before you start, report with the AMI-43 fields and v3 fallbacks; tests for filters, the question line and the report fallbacks; `test:layout` covers the new room and Before you start at 390 px; e2e specs in tests/e2e still reference removed test ids (QA) |
| [AMI-43](tickets/AMI-43.md) | Done | 2026-10-25 | report data for the redesign: analyze-v4 (why, quote, steps, stronger_version, status per improvement; criterion_notes; question_notes), delivery_summary and practise_next in code, `used_in` on questions. **Backend Done 2026-10-25**: analyze-v4 (`AnalysisV4Output`, quotes checked against transcripts, v3 reports load with defaults), `delivery_summary` (`app/delivery.py`), `practise_next` on read (`app/practise.py`), `used_in`, `best_score`; shapes pinned in Shared Contracts; no migration; `make analyze-replay` for the owner's real check |
| [AMI-44](tickets/AMI-44.md) | Done (0005 applied 2026-10-26) | 2026-10-26 | analysis sees all previous interviews (legacy sessions linked, other interviews in the input) and keeps a track of improvement areas (threads, `GET /me/progress`) **Backend Done 2026-10-26**: 0005 links legacy sessions by title (7 rows on the real project); history = same-interview attempts + 5 other recent sessions; analyze-v5 with stable improvement ids and `continues`; threads in `app/tracks.py`; `GET /api/me/progress` pinned in Shared Contracts; history log line; `make analyze-replay` with `--previous/--others` |
| [AMI-45](tickets/AMI-45.md) | Done | 2026-10-26 | the report is the evaluation: every earlier session goes into the analysis; `tracking` (timeline, improved / not improved / new, dots per session) on the report; "What you talked about" back; no separate Analysis page. **Frontend done 2026-10-26**: "Progress across your sessions" after the header (score line with tooltip and table, summary, Improved / Not improved yet / New this time with a dot per session, hidden without `tracking`); "What you talked about" back in the header; the old per-interview progress section removed; tests for grouping, dots and fallbacks. **Backend Done 2026-10-26**: analyze-v6 gets every earlier completed session (newest first, cap 20 with a log line) plus the open areas; `tracking` on `GET /sessions/{id}/report` as of that session (timeline, improved / not improved / new, detail lines in code, dots per session), pinned in Shared Contracts; tests for the cap, the as-of cut-off, the grouping and v1/v3/v4 loading |
| [AMI-46](tickets/AMI-46.md) | Done (0006 applied 2026-10-27; "Dr." names fixed, bug 18) | 2026-10-27 | residency starter interviews: 8 interviews, 44 questions and the "Residency interview" rubric from docs/content/residency-starters.md (migration 0006). **Backend Done 2026-10-27**: `0006_residency_starters.sql` holds the document as one jsonb literal and inserts by title / question text among starters (no fixed ids; a second run inserts nothing; a final check rolls back on any mismatch); `check_migrations.sh` applies it twice plus `30_checks_0006.sql`; tests check the migration against the document, the counts, key points and tags, the API for a new user and a session's snapshot. Found: the room's `personaName` turns "Dr. Daniel Reyes, …" into "Dr" (label, avatar, pre-join): Frontend fix needed |
| [AMI-47](tickets/AMI-47.md) | Done | 2026-10-28 | forgot password: "Forgot password?" on sign-in, `/forgot-password` (neutral confirmation, cooldown, rate-limit message), `/reset-password` (recovery session, new password, expired-link state) **Done 2026-10-28**: "Forgot password?" on sign-in (carries the typed email); `/forgot-password` (neutral confirmation, 60 s Resend, rate-limit message, no raw errors); `/reset-password` (implicit, PKCE and token-hash links, link removed from the address bar, show/hide, 8-character rule, expired state with a new link, then `/interviews`); profile gate exempt; README owner setup (Redirect URLs); unit tests with a mocked client and a 390 px layout test with mocked endpoints, no emails sent |
| [AMI-53](tickets/AMI-53.md) | Done (owner deploys) | 2026-10-29 | deploy: backend on a free GCP e2-micro (CORS/ICE from env, /api/rtc/config, Docker + Caddy + DuckDNS, owner commands). **Done 2026-10-29 (branch `deploy`, not committed)**: `CORS_ORIGINS` and `ICE_SERVERS` from env (`app/netconfig.py`; Google STUN by default in production, none locally); aiortc built from them and every interview logs its candidate types (WARNING without srflx); `GET /api/rtc/config` pinned in Shared Contracts; `ENV=production` refuses `DEV_ROOM=1`/`LM_FAKE=1`, logs origins and ICE hosts without credentials, serves no `/docs`; `deploy/` Dockerfile (uv, wheels only, non-root, health check), compose (backend + Caddy, host network, log/Caddy volumes), Caddyfile, env examples and the owner's README (VM, service account, firewall incl. UDP 32768-60999, swap, Docker, DuckDNS cron, logs, update/rollback); `python -m app.ice_probe` for the owner's NAT check; tests incl. a local fake-NAT STUN server proving the srflx candidate |
| [AMI-54](tickets/AMI-54.md) | Done | 2026-10-29 | deploy: frontend on Cloudflare Pages (adapter-cloudflare, ICE from backend, invite-only sign-up UX, Pages + Supabase settings). **Done 2026-10-29 (branch `deploy`, not committed)**: adapter-cloudflare 8.0.1 + wrangler devDependency, `npm run build` → `.svelte-kit/cloudflare`, served locally by `wrangler pages dev` with no compatibility flags; ICE from `GET /api/rtc/config` with a logged fallback (none locally, Google STUN otherwise); Pages builds refuse non-https/wss endpoints and https pages upgrade them; "Sign-up is by invitation for now."; invite links → Set your password (token hash, implicit, and links landing on the Site URL); README "Deploy to Cloudflare Pages" with the exact Pages and Supabase settings |
| [AMI-55](tickets/AMI-55.md) | Deployed 2026-10-31 (0205cb1), awaiting owner check on PC and phone | | same-origin edge proxy: /api and /ws/call through the Pages domain (BUGS #20), keep-alive ping, clear connect error. **Frontend done 2026-10-31**: `hooks.server.ts` edge proxy for `/api` and `/ws/call` to `BACKEND_ORIGIN` (WebSocket upgrades as is), same-origin endpoints by default, 25 s ping, "Couldn't connect to the interview server" with the close code logged, README Pages env; verified through `wrangler pages dev` against a local backend, a real WebSocket included |
| [AMI-66](tickets/AMI-66.md) | Done | | the IMG Residency Template page (/templates/img-residency): the four interviews in order with questions, interviewer, progress, Start and questions to ask; the Interviews heading links to it. **Done 2026-11-06 (main, not committed)**: `/templates/img-residency` (the four starters in type order with persona, numbered questions, record, Open and Start through the shared `start.ts`, and the ask list; "N of 4 practised"; error state logged); the Interviews heading links to it; template interviews' breadcrumb goes through it; tests incl. 390 px |
| [AMI-65](tickets/AMI-65.md) | Done, deployed 2026-11-05 (cf64425) | | rename the app to AMI: sidebar, pre-join, page titles ("{Page} · AMI"), API title; ships with AMI-64 **Backend done 2026-11-05 (main, not committed)**: the FastAPI `title` (`app/main.py`) and the dev room heading (`app/static/dev.html`) read "AMI"; a test checks both and that the old name is gone from the dev page. **Frontend done 2026-11-05 (main, not committed)**: "AMI" with an "A" mark in the sidebar, account header and pre-join; every page title "{Page} · AMI" through `brand.ts` (home "AMI", room "Interview room · AMI", report "Report · AMI"); a test keeps the old name out of `src/` |
| [AMI-64](tickets/AMI-64.md) | Done, deployed 2026-11-05 (cf64425; 0008 applied and checksum-verified) | 2026-11-05 | interview types: pd-interview / resident-interview / faculty-interview / chair-interview tags on residency starters and interviews; the IMG Residency Template (PD, resident, faculty and chair interviews); the sheet's "questions to ask" as a read-only list by type (migration 0008, GET /api/ask-questions). **Frontend done 2026-11-05 (main, not committed)**: tag labels in one place (`tags.ts`) on every pill; the IMG Residency Template as one group at the top of Interviews (PD, resident, faculty, chair; not repeated below); "Questions you could ask the …" collapsible on the interview page and at the end of the report, hidden and logged on error or when empty; tests incl. a 390 px layout check, against mocked API data (0008 not in production) | **Backend Done 2026-11-05 (main, not committed)**: `docs/content/interview-types.md` documents the rule (theme tags map to types, plus the type of every starter interview a question is in). All 241 residency starter questions get one or more types (pd 130, resident 87, faculty 113, chair 28). The residency interviews get one each, by persona (PD except 0006's ethics stations, which are faculty). The owner's **IMG Residency Template** replaces the three standalone interviews: four interviews (PD, resident, faculty, chair) of 6 questions, tagged `img-residency-template`, at one fictional community program. The sheet's 112 questions to ask become 66 in a read-only `ask_questions` table; no ranking questions were found to exclude. Migration `0008_interview_types.sql` is idempotent, has precondition and final checks, and was applied twice locally (`supabase/tests/50_checks_0008.sql`). `GET /api/ask-questions?who=` is pinned in Shared Contracts. Tests are in `test_interview_types.py`.
| [AMI-63](tickets/AMI-63.md) | Done, deployed 2026-11-05 (846a202) | 2026-11-05 | show the whole question library: GET /questions limit up to 1000; Questions page and builder picker request it **Backend Done 2026-11-05 (main, not committed)**: `QUESTIONS_MAX_LIMIT = 1000` on `GET /api/questions` only (the others keep 200), pinned in Shared Contracts; `used_in` now reads the caller's interviews first, so 1000 ids never go in a request URL; tests: 1000 accepted, 1001 → 422, 245 starters plus own in one call, a 1000-row response in about 20 ms with the fake DB. **Frontend done 2026-11-05 (main, not committed)**: `listQuestions` asks for `limit=1000`; the builder's library scrolls inside its panel with a count; on phones the filter pills are one sideways-scrolling row; tests for a question past the 200th on both, with tags and search over the full list |
| [AMI-62](tickets/AMI-62.md) | Done; 0007 applied in production 2026-11-05 (checksum-verified); app code deploys with AMI-63 | 2026-11-05 | IMG residency content from the owner's question bank sheet: curated, de-duplicated bank with tags and 3 key points each, six new "IMG residency: …" interviews, all kept questions as starters (migration 0007) **Backend Done 2026-11-05 (main, not committed)**: `docs/content/img-question-bank.md` curates the sheet's 511 source parts (490 column-E rows, 11 column-B question lines and the generator cell, compound items split): 197 kept, 190 merged into them, 108 merged into existing starters, 16 excluded (3 not allowed to be asked, 2 NRMP, 9 knowledge quizzes, 2 not spoken); 21 theme tags; 3 original key points each; six "IMG residency: …" interviews of 6. Migration `0007_img_question_bank.sql` (idempotent, final check, applied twice locally); tests in `test_img_question_bank.py`. Practise next now reads the whole library (1,000 rows) instead of the newest 200; the Questions page loads only the newest 200, so it needs paging or a default filter (a Frontend ticket) |
| [AMI-61](tickets/AMI-61.md) | In progress (Frontend) | | `/privacy` and `/terms` public pages for the beta (Shahmat Industries, hello@shahmat.dev), linked from the auth pages; agreement line on set-password. **Frontend done 2026-11-03 (main, not committed)**: public `/privacy` and `/terms` (effective 2026-11-03, facts from PRODUCT.md and the code, governing law left to the owner), links on sign-in, forgot-password and the sidebar, the agreement line on set-password (and Create account); tests for public rendering, the links and the agreement line, plus a 390 px layout check |
| [AMI-60](tickets/AMI-60.md) | Done (Go agent, not committed), for Manager review | 2026-11-03 | Go rewrite, phase 1: media path (pion WebRTC, Opus, Live bridge with fake) behind a protocol-identical `/ws/dev`, measured against Python on the AMI-57 harness; `PORT_PLAN.md` for the remaining phases. **Done 2026-11-03**: `backend-go/` (Go 1.24 module, toolchain go1.26.10; pion v4.2.26, hraban/opus, genai v1.77.0, net/http + gorilla/websocket, own `logx` in the Python line format): dev room with the Python close codes and events, pion peer (16 kHz mic to Live, paced 20 ms Opus out, server-side `playback_done`), Live bridge with the output gate, the fake Live ported from `tests/load/fake_live.py`, the Vertex Live client (setup checked field by field against `build_config` on a local fake transport; never connected), minimal dev-room loop, per-interview logs and summary; `bin/loadserver` lets QA's client run unchanged. Interleaved (Python, Go, Go, Python, 300 s per level): **−40% CPU per interview-minute at N=1 (3.07 vs 5.08), −42% at N=3 (2.35 vs 4.08)**; Go passes N=6 and N=10 (10 interviews in 30–35% of one core, no late frames, lag p95 1 ms, 77 MB). e2-micro estimate via `bin/cpucap` (Docker engine unreachable here): **about 2 interviews (3 at the edge) vs 1 with Python**; the owner's 4 needs a bigger VM (e2-small ~5 with Go). Green: `go vet`, `gofmt -l` empty, `golangci-lint run` 0 issues (golang-pro skill, owner's request), `go test -race ./...` (98 tests, 5 fuzz targets, 7 benchmarks, 83.6% coverage; incl. a pion loopback call and a full dev-room interview over the real protocol), `make test`. Results in `backend-go/RESULTS.md`; owner's one real Live test command in `backend-go/README.md` |
| [AMI-59](tickets/AMI-59.md) | Stopped at −13% (Backend, 2026-11-02): 40% needs a behaviour change, owner to decide | 2026-11-02 | profile and cut backend CPU per interview by ≥ 40% with no behaviour change; logs keep their information. **Backend 2026-11-02 (main, not committed)**: measured with the AMI-57 harness unchanged, /proc CPU time, interleaved before/after runs (the host drifted up to 30% between runs): **−13% at N=3, about −10% at N=1**, same answers, latency and gaps. Changes: (A) third-party loggers at INFO unless LOG_LEVEL=DEBUG (aiortc built a DEBUG record per RTP packet that no handler kept); (B) the per-20 ms `mic frame` and `process user audio chunk` DEBUG lines folded into the per-second INFO lines, which gained frame sizes, every state seen, chunk count and mean/peak level; RMS computed once per chunk. Python CPU −27% (logging 26.5% → 2.2% of samples). What remains is aiortc's RTP path, google-genai's per-chunk conversion and Opus/SRTP/UDP; the options and what each would change are in `tests/load/RESULTS.md` "CPU per interview" |
| [AMI-58](tickets/AMI-58.md) | Done, deployed 2026-11-02 (e930c7b, VM cap 1) | 2026-11-02 | cap simultaneous interviews (`MAX_CONCURRENT_INTERVIEWS`, 0 = off, production 1); close 4429 "interviewer busy" and a Try again state in the room. **Frontend done 2026-11-02 (main, not committed)**: close 4429 → `closeReason: 'busy'` (no status, info log), a calm busy state in the room with Try again (same session, mic kept, old peer closed via `RtcSession.hangUp`) and Back to interviews, a dev-preview `busy` state; tests for the reducer, hangUp and the room **Backend Done 2026-11-02 (main, not committed)**: `app/slots.py` process-wide slot shared by `/ws/call` and the dev room, taken after every check and released in a `finally`; refusal closes 4429 before anything starts and leaves the row `IN_PROGRESS`; contract pinned in Shared Contracts; startup line shows the cap; `deploy/.env.production.example` sets 1; tests for every exit path, the race, cap 0, the dev room and reconnect |
| [AMI-57](tickets/AMI-57.md) | Done (not committed) | 2026-11-01 | load test the deployed e2-micro with fake Gemini: how many simultaneous interviews before audio or turn-taking degrades (owner needs 4). **Done 2026-11-01**: `tests/load/` harness (real server path, scripted fake Live, aiortc clients from WSL). The e2-micro passes N=1 and fails N=2 once its CPU burst runs out (loop lag p95 391 ms, up to 45% of interviewer frames late, latency p95 8.3 s). About 0.18 vCPU per interview in the backend, linear, before TLS and real Flash calls. Memory was never the limit. Production down 22:22:54–22:39:30 UTC, restored and verified. Results in `tests/load/RESULTS.md` |
| [AMI-56](tickets/AMI-56.md) | Done, deployed 2026-10-31 (e555671) | 2026-10-31 | verbose client logs (page, auth, api, ws, rtc, media, room) shipped over HTTPS and saved beside each interview log; verbose server [http]/[ws]/[rtc] logs; VM log pull script. **Backend Done 2026-10-31 (main, not committed)**: `POST /api/client-logs` pinned in Shared Contracts (optional JWT or body `token` for sendBeacon, anonymous limits, 204/413/422/429, owned session → `<stem>.client.log` beside the interview log, else `client/<date>_<user. **Frontend Done 2026-10-31 (main, not committed)**: `src/lib/clientlog.ts` ([page], [auth], [api], [ws], [rtc], [media], [room]; 2,000-line / 256 KB buffer; 10 s flush, early on warn/error, beacon with keepalive fallback on pagehide/hidden; 429/413/backoff; client-side redaction; session_id in the room, page_id per load); the room's ?debug=1 panel shows the same log; tests for caps, triggers, redaction, beacon fallback, and the ws/rtc/api/auth/room lines; checked end to end through `wrangler pages dev` into the local backend's daily file |anon>.log`, 5 MB cap, server-side sanitising and redaction); `[http]` middleware; verbose `[ws]` (connect/accept/auth/close, pings) and `[rtc]` (offer, candidates, ICE/DTLS/connection states, selected pair, first audio each way); `summary.json` `client`; `scripts/pull_vm_logs.sh` and the deploy README section; tests incl. a real local aiortc call |
| [AMI-27](tickets/AMI-27.md) | Done | 2026-10-23 | decisions commit on SpeechStarted; split answers re-judged whole; verified on real Live (dev-c5fe1163) |
| [AMI-25](tickets/AMI-25.md) | Done | 2026-10-23 | transcript-first Check/Flow + speculative Flow; CHECK_INPUT/FLOW_INPUT/SPECULATIVE_FLOW settings; verified on real Live |

---

## Execution Order (Topologically Sorted)

| # | Ticket | Summary | Points | Risk | Dependencies | Status |
|---|--------|---------|--------|------|--------------|--------|
| 1 | [AMI-01](tickets/AMI-01.md) | Backend scaffold: package, config, Makefile, test harness, per-actor logging | 2 | Low | None | Done |
| 2 | [AMI-03](tickets/AMI-03.md) | Pydantic models, sample bank/rubric, validation tests | 3 | Low | AMI-01 | Done |
| 3 | [AMI-04](tickets/AMI-04.md) | `lm/client.py` (timeout, retries, WAV wrapping, timing logs) + versioned prompts | 3 | Medium | AMI-01 | Done |
| 4 | [AMI-05](tickets/AMI-05.md) | Check, Flow, Grade, Analyze modules | 5 | Medium | AMI-03, AMI-04 | Done |
| 5 | [AMI-06](tickets/AMI-06.md) | Brain state machine, decision table, scoring arithmetic | 5 | Medium | AMI-03, AMI-05 | Done |
| 6 | [AMI-07](tickets/AMI-07.md) | `python -m app.lm.cli run` clips-to-report CLI | 3 | Low | AMI-05, AMI-06 | Done |
| 7 | [AMI-08](tickets/AMI-08.md) | `Call` object, interviewer voice prompt, `next_line` declaration/handler | 3 | Low | AMI-03 | Done |
| 8 | [AMI-09](tickets/AMI-09.md) | Live bridge: session config, audio relay, interrupted, output gate, turn metrics | 8 | High | AMI-08 | Done |
| 9 | [AMI-10](tickets/AMI-10.md) | `scripts/mic_client.py` local mic/speaker client | 2 | Low | AMI-09 | Done |
| 10 | [AMI-14](tickets/AMI-14.md) | Brain wired into `next_line` + inactivity clock (single loop) | 5 | High | AMI-06, AMI-09 | Done |
| 11 | [AMI-22](tickets/AMI-22.md) | Dev room: minimal HTML page + unauthenticated `/ws/dev` | 3 | Low | AMI-09, AMI-14 | Done |
| 12 | [AMI-23](tickets/AMI-23.md) | WebRTC audio transport (owner decision) | 8 | High | AMI-22 | Done |
| 13 | [AMI-02](tickets/AMI-02.md) | Frontend scaffold: SvelteKit, Supabase client, env, vitest | 2 | Low | None | Done |
| 14 | [AMI-15](tickets/AMI-15.md) | Supabase migration, RLS policies, `db.py` | 3 | Low | AMI-01 | Done |
| 15 | [AMI-11](tickets/AMI-11.md) | `/ws/call` with JWT auth, reusing `run_session` | 5 | Medium | AMI-14, AMI-15, AMI-22 | Done |
| 16 | [AMI-16](tickets/AMI-16.md) | REST routes (banks, rubrics, interviews, reports) + persistence hooks | 5 | Medium | AMI-11, AMI-15 | Done |
| 17 | [AMI-12](tickets/AMI-12.md) | Room audio over WebRTC (`rtc.ts`), replacing the worklet/playback queue | 5 | Medium | AMI-02, AMI-23 | Done |
| 18 | [AMI-13](tickets/AMI-13.md) | Room page: socket client, state, say, counter, banner, End, debug log | 5 | Medium | AMI-12 | Done |
| 19 | [AMI-17](tickets/AMI-17.md) | `/login`, `/banks`, `/rubrics`, `/interviews/new` | 5 | Medium | AMI-02, AMI-16 | Done |
| 20 | [AMI-18](tickets/AMI-18.md) | Report page | 3 | Low | AMI-02, AMI-16 | Done |
| 21 | [AMI-20](tickets/AMI-20.md) | Calibration set (13 graded clips) + `make calibrate` | 3 | Medium | AMI-07 | Done |
| 22 | [AMI-24](tickets/AMI-24.md) | Latency analysis from interview logs → `docs/latency-report.md` | 3 | Low | AMI-22 + real logs | Done |
| 23 | [AMI-25](tickets/AMI-25.md) | Transcript-first Check/Flow + speculative Flow (owner decision) | 3 | Medium | AMI-14 | Done |
| 24 | [AMI-19](tickets/AMI-19.md) | Playwright e2e suite against the real stack | 5 | High | AMI-13, AMI-16, AMI-17, AMI-18 | Done |
| 25 | [AMI-27](tickets/AMI-27.md) | Commit decisions on speech; re-judge split answers | 3 | High | AMI-14 | Done |
| 26 | [AMI-21](tickets/AMI-21.md) | README, DECISIONS.md, QA_REPORT.md, definition-of-done sign-off | 2 | Low | All above | Done |
| 27 | [AMI-26](tickets/AMI-26.md) | Apply the latency report's recommendations | 3 | Medium | AMI-24, AMI-27, owner's test round | Done |

---

## Build Track A: Core Interview Loop First (user decision, 2026-10-22)

The owner wants to test the interview loop by hand before any frontend or persistence work. Track A runs strictly in this order, one Backend agent, no other tickets started until it is done:

| Step | Ticket | Testable result |
|---|---|---|
| 1 | AMI-01 | `make test` runs; `app/log.py` prints per-actor lines |
| 2 | AMI-03 | models + `samples/` validate |
| 3 | AMI-04 | `lm/client.call` with timing logs; real call works with Vertex env |
| 4 | AMI-05 | Check / Flow / Grade / Analyze callable on a WAV clip |
| 5 | AMI-06 | Brain decision table + scoring, unit-tested on fakes |
| 6 | AMI-07 | **Checkpoint 1:** `make cli` runs a whole text-only interview from `clips/` and prints the report with timings |
| 7 | AMI-08 | Call object, voice prompt, `next_line` tool |
| 8 | AMI-09 | Live bridge with output gate and per-turn metrics |
| 9 | AMI-10 | **Checkpoint 2:** `python backend/scripts/mic_client.py` runs a spoken interview from the terminal with the real Brain |
| 10 | AMI-14 | Brain in `next_line` + inactivity clock (the `InterviewLoop`); first consumer is the dev room |
| 11 | AMI-22 | **Checkpoint 3:** `make dev-room` → open `http://localhost:8000/dev`, hold a spoken interview in the browser, see the report JSON and every actor's logs |
| 12 | AMI-24 | Latency analysis from the per-interview logs → ranked response-time plan (then follow-up tickets implement it) |
| 13 | AMI-23 | WebRTC audio transport (owner decision): aiortc on the backend, peer connection in the dev page; **Checkpoint 4** repeats Checkpoint 3 over WebRTC |

Track A is complete (all checkpoints run by the owner on 2026-10-22). Track B (AMI-02, 11–13, 15–21) followed; AMI-11 put JWT auth and DB hooks in front of the shared `run_session`. The wave tables below record the order actually executed.

---

## Parallel Execution Strategy

Roles map to the overview's team: **backend-developer** = Backend agent, **frontend-developer** = Frontend agent, **test-automator** = QA agent, **database-optimizer** = Backend agent doing SQL work. The Manager assigns and reviews; it writes no product code. The waves below are the order actually executed; the original ten-wave plan was replaced by Track A (core loop first) at the owner's request.

### Wave 1: Core loop, text path (21 pts) - 2026-10-22, sequential

| Ticket | Summary | Points | Agent | Status |
|--------|---------|--------|-------|--------|
| AMI-01 | Backend scaffold | 2 | backend-developer | Done |
| AMI-03 | Models + samples | 3 | backend-developer | Done |
| AMI-04 | lm client + prompts | 3 | backend-developer | Done |
| AMI-05 | Check/Flow/Grade/Analyze | 5 | backend-developer | Done |
| AMI-06 | Brain + decision table + scoring | 5 | backend-developer | Done |
| AMI-07 | lm CLI (Checkpoint 1) | 3 | backend-developer | Done |

### Wave 2: Core loop, voice path (21 pts) - 2026-10-22, sequential

| Ticket | Summary | Points | Agent | Status |
|--------|---------|--------|-------|--------|
| AMI-08 | Call object, voice prompt, tools | 3 | backend-developer | Done |
| AMI-09 | Live bridge + output gate | 8 | backend-developer | Done |
| AMI-14 | Brain in next_line + inactivity clock | 5 | backend-developer | Done |
| AMI-10 | mic_client.py (Checkpoint 2) | 2 | backend-developer | Done |
| AMI-22 | Dev room (Checkpoint 3) | 3 | backend-developer | Done |

**Note:** the owner's real sessions in this wave produced a run of bridge and loop fixes (receive loop, approval carry, playback_done, buffer scope, state-driven next_line, warm-up, per-interview logs, decision deadline), all recorded in DECISIONS.md.

### Wave 3: Transport and foundations (13 pts) - 2026-10-22, parallel

| Ticket | Summary | Points | Agent | Status |
|--------|---------|--------|-------|--------|
| AMI-23 | WebRTC transport + general-purpose bank | 8 | backend-developer | Done |
| AMI-02 | Frontend scaffold | 2 | frontend-developer | Done |
| AMI-15 | Supabase migration, RLS, db.py | 3 | database-optimizer | Done |

### Wave 4: Product surfaces (20 pts) - 2026-10-23, parallel

| Ticket | Summary | Points | Agent | Status |
|--------|---------|--------|-------|--------|
| AMI-11 | /ws/call + JWT auth | 5 | backend-developer | Done |
| AMI-16 | REST + persistence hooks | 5 | backend-developer | Done |
| AMI-12 | Room audio over WebRTC | 5 | frontend-developer | Done |
| AMI-13 | Room page | 5 | frontend-developer | Done |

### Wave 5: Pages, calibration, latency (17 pts) - 2026-10-23, parallel

| Ticket | Summary | Points | Agent | Status |
|--------|---------|--------|-------|--------|
| AMI-17 | Setup pages + sign-in | 5 | frontend-developer | Done |
| AMI-18 | Report page | 3 | frontend-developer | Done |
| AMI-20 | Calibration set | 3 | test-automator | Done |
| AMI-25 | Transcript-first Check/Flow | 3 | backend-developer | Done |
| AMI-24 | Latency analysis | 3 | backend-developer (finished by Manager) | Done |

### Wave 6: End-to-end (5 pts) - 2026-10-23

| Ticket | Summary | Points | Agent | Status |
|--------|---------|--------|-------|--------|
| AMI-19 | Playwright e2e suite | 5 | test-automator | Done |

**Note:** the Supabase-skill review of the schema, auth and data layer ran alongside, and the schema was applied to the owner's project.

### Wave 7: Bugs found by e2e (3 pts) - 2026-10-23

| Ticket | Summary | Points | Agent | Status |
|--------|---------|--------|-------|--------|
| AMI-27 | Commit decisions on speech; re-judge split answers | 3 | backend-developer | Done |

**Note:** BUGS.md #1 (JWT leeway) and #3 (mid-answer nudge) were fixed as bugs against AMI-19 by the Backend agent; #2 (DataCloneError) by the Frontend agent.

### Wave 8: Sign-off (2 pts) - 2026-10-23

| Ticket | Summary | Points | Agent | Status |
|--------|---------|--------|-------|--------|
| AMI-21 | README, DECISIONS, QA_REPORT, DoD | 2 | test-automator (+ Manager) | Done |

### Pending

| Ticket | Summary | Points | Agent | Status |
|--------|---------|--------|-------|--------|
| AMI-26 | Apply the latency recommendations | 3 | backend-developer | Done |

---

## Agent Recommendations

| Work Type | Recommended Agent |
|-----------|-------------------|
| Frontend UI/components | frontend-developer |
| API/backend services, Live bridge, Brain | backend-developer |
| Database changes (migration, RLS) | database-optimizer |
| Full-stack features | fullstack-developer |
| Test coverage, e2e, calibration | test-automator |

---

## Shared Contracts (pinned so tickets built in parallel fit together)

Every ticket follows these. Deviations go through the Manager into `DECISIONS.md`.

### Repository layout

```text
Makefile                      test, cli, dev, e2e, calibrate
README.md  DECISIONS.md  QA_REPORT.md
backend/
  pyproject.toml              package "app", pytest + pytest-asyncio (asyncio_mode=auto)
  app/                        exactly the overview's "Project layout" plus:
    config.py                 Settings (pydantic-settings) from env
    scoring.py                weighted means / averages (pure functions)
    lm/cli.py                 python -m app.lm.cli
  samples/bank.json  samples/rubric.json
  supabase/migrations/0001_init.sql
  scripts/mic_client.py
  tests/                      pytest; fixtures in tests/conftest.py
frontend/                     SvelteKit + TypeScript, vitest for unit tests
  src/lib/audio/mic-worklet.ts, mic.ts, playback.ts
  src/lib/ws.ts  src/lib/api.ts  src/lib/supabase.ts
  src/routes/{banks,rubrics}/+page.svelte
  src/routes/interviews/new/+page.svelte
  src/routes/interviews/[id]/{room,report}/+page.svelte
tests/e2e/                    Playwright (QA-owned), fixtures/*.wav
calibration/                  clips/*.wav + expected.json (QA-owned)
```

### Config (`backend/app/config.py`)

`Settings` fields, all from env: `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION`, `LM_MODEL`, `LIVE_MODEL="gemini-3.8-live"`, `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`, `SUPABASE_JWT_SECRET`, `INACTIVITY_WARN_S=60`, `INACTIVITY_CANCEL_S=120`, `VAD_SILENCE_MS=2000`, `LM_TIMEOUT_S=20`, `GRADE_TIMEOUT_S=60`, `ANALYSIS_TIMEOUT_S=60` and `ANALYSIS_RETRY_TIMEOUT_S=120` (BUGS.md #15), `DECISION_DEADLINE_S=12`, `INTERVIEW_LOGS=1`, `LOG_DIR=logs`. `get_settings()` is `lru_cache`d; tests override via `monkeypatch.setenv` + `get_settings.cache_clear()`.

### Models (`backend/app/models.py`)

`Question(id, text, key_points: list[str])`, `QuestionBank(title, greeting, closing, questions)`, `Criterion(id, name, weight: float > 0, description)`, `Rubric(title, criteria)`, `CheckOutput(reason, relevant, action: Literal["move_on","follow_up","clarify"], say)`, `FlowOutput(say)`, `CriterionScore(id, score: int 1..5, evidence: list[str], reason)`, `GradeOutput(transcript, criteria, covered_points, missed_points, should_have_said, avoid_saying)`, `Improvement(text, how_to_fix, question_ids)`, `AnalysisOutput(summary, strengths: list[str], improvements: list[Improvement], say_more: list[str], avoid_saying: list[str])`, `DeliveryMetrics(answer_seconds, words, words_per_minute, time_to_first_word_s, fillers_per_100_words, followups_needed)`, `QuestionResult(position, question_id, asked_text, followups: list[str], result: GradeOutput | None, score: float | None, metrics: DeliveryMetrics | None, status: Literal["graded","no_answer","ungraded"], prompt_version)`, `Report(interview_id, overall_score, criteria: dict[str, float], questions: list[QuestionResult], analysis: AnalysisOutput, prompt_version)`. Validators: unique ids, ≥1 question, ≥1 criterion, weight > 0, evidence quotes not in transcript are dropped.

### LM client (`backend/app/lm/client.py`)

```python
@dataclass
class AudioPart:
    pcm16: bytes            # 16 kHz mono 16-bit little-endian
    rate: int = 16000

async def call(system: str, parts: list[str | AudioPart], schema: type[BaseModel],
               temperature: float, *, timeout_s: float | None = None, retries: int = 2) -> BaseModel
```
Raw PCM is wrapped as WAV (`audio/wav`) before sending. Raises `LMError` after the last retry; callers apply the fallbacks from the overview. Every prompt module exposes `PROMPT_VERSION = "check-v1"` etc. and `system()` / `user(...)` builders.

### Brain (`backend/app/brain.py`)

```python
class State(StrEnum): GREETING, SESSION, ANALYZING, COMPLETE, CANCELLED, ABORTED, FAILED
@dataclass
class NextLine: say: str; end: bool = False

class Brain:
    def __init__(self, bank: QuestionBank, rubric: Rubric, *, lm=...): ...
    progress: tuple[int, int]                       # property: (position, total)
    async def next_line(self, answer_pcm: bytes, *, nudge: bool = False,
                        transcript_words: int | None = None,
                        timing: AnswerTiming | None = None) -> NextLine   # AnswerTiming from app/lm/grade.py
    def record_asked_text(self, text: str) -> None   # from Live output transcript
    async def finish(self, interview_id: str) -> Report  # awaits grading, runs analysis (COMPLETE only)
    async def abandon(self, status: str) -> None     # CANCELLED | ABORTED | FAILED: save landed grades, no analysis
    on_question_graded: Callable[[QuestionResult], Awaitable[None]] | None  # persistence hook
```
The `InterviewLoop` (AMI-14) owns the clock and builds `AnswerTiming(question_asked_at, chunks=[TranscriptChunk(text, at)])` from `PlaybackDone` and `InputTranscript` events.
Decision table and fallbacks exactly as the overview's "How `next_line` combines them". Max two `clarify` per question; empty `say` with `follow_up`/`clarify` → `move_on`; "I don't know"/skip close with lowest score.

### Call object (`backend/app/call.py`)

`Call` holds: `to_live: asyncio.Queue[bytes]`, `to_client: asyncio.Queue[bytes | dict]`, `inbox: asyncio.Queue[Event]`, `answer_buffer: bytearray`, `clock: InactivityClock`, `interview_id`, `user_id`. `Event` union: `ToolCall(id, nudge)`, `InputTranscript(text, at)`, `PlaybackDone`, `TurnComplete(output_transcript)`, `ClientEnd`, `SocketClosed`, `LiveError(exc)`. `TurnComplete` carries Live's output transcript so the Brain records the asked text without another event type.

### WebSocket protocol — exactly the overview table

JSON frames are text. **Audio transport (AMI-23, owner decision 2026-10-22): WebRTC.** The WebSocket carries signaling and events; audio travels on an RTCPeerConnection terminated by aiortc (`backend/app/rtc.py`). Added client→server events: `{event:"offer", sdp}`, `{event:"ice", candidate}`; server→client: `{event:"answer", sdp}`, `{event:"ice", candidate}`. Binary frames and the client's `playback_done` are ignored once an offer has been answered; `playback_done` is derived server-side when the out-track has played the turn's last frame (+150 ms). The mic client keeps the direct PCM path (`Call.audio_transport="ws"`). Added 2026-10-22 (owner request): `{event: "state", state: "listening" | "thinking" | "saying"}` server → client on every interviewer state transition (thinking = `next_line` in flight, saying = approved audio being forwarded/played, listening = waiting for the candidate). `playback_done` is debounced client-side (400 ms idle, once per turn) and the loop defers it until the spoken turn completes. Also `{event: "say", text, kind, redelivered}` server → client on every tool response, `kind` ∈ `greeting | question | follow_up | clarify | nudge | closing | empty` (the Brain branch that produced the line); the room shows "Interviewer will say: …" (`data-testid="say"`). `next_line` is handled state-driven: LISTENING consults the Brain; THINKING re-delivers the pending line; SAYING re-delivers unless the candidate was transcribed since the line started. AMI-27: the Brain's decision behind a line is pending until the bridge reports `SpeechStarted` (first approved audio for that response; `TurnComplete(spoke=True)` is the fallback) and only then changes question state (follow-up/clarify counts, close + grading, next question). A `next_line` that arrives while the decision is unspoken and brings transcript words heard after it re-judges the whole answer and replaces the pending line; without new words the THINKING/SAYING rules above apply. Words heard after a decision that was then spoken start the next answer.

`auth` must be the first frame; on failure the server closes with code 4401 (4409 if the interview is not `IN_PROGRESS`, 1011 on internal error, 1000 on a normal end). JWT verification lives in `app/auth.py` (PyJWT, HS256, audience `authenticated`) and is shared by REST and WebSocket. `ended.status` ∈ `COMPLETE | CANCELLED | ABORTED | FAILED`.

Server → client `{event: "timings", ...}` (the interview's timing summary, sent just before `ended`) and, dev room only, `{event: "log_file", path}`. Every interview writes `backend/logs/interviews/<stamp>_<id>.log` (DEBUG), `.summary.json` and `.report.json`.

**Interview cap (AMI-58, pinned 2026-11-02):**
- **Setting:** `MAX_CONCURRENT_INTERVIEWS: int = 0`, where 0 means no cap (the local default, so dev and e2e are unchanged).
  - `deploy/.env.production.example` sets `1`, per `tests/load/RESULTS.md`.
  - The Manager sets it on the VM.
- **Slot:** one process-wide count, shared by `/ws/call` and the dev room.
  - A slot is taken only after `/ws/call` has passed every check: auth, ownership, `IN_PROGRESS` and the name. In the dev room it is taken after a `hello` with a valid name.
  - It is released in a `finally` whatever ends the session: normal end, abort, inactivity cancel, disconnect or crash.
  - Taking a slot is atomic under asyncio (no `await` between the check and the count), so two sockets can't both take the last one.
- **Refusal:** when no slot is free, the socket closes **4429** with reason `interviewer busy`.
  - Nothing is started: no Brain, no Live session, no interview log.
  - The session row is **not** changed and stays `IN_PROGRESS`, so the same `session_id` reconnects later.
- **Logs:**
  - `[ws]` INFO `interview=<id> slot taken (<in use>/<cap> in use)` and `… slot released (…)`.
  - `[ws]` WARNING `interview=<id> refused: interviewer busy (<in use>/<cap> in use)`, followed by the usual `ws/call closing code=4429 …` line.
  - The startup line gains `max_concurrent_interviews=<cap|unlimited>`.

**Keep-alive (AMI-55, pinned 2026-10-31):** the client sends `{event: "ping"}` on `/ws/call` every 25 s. The server accepts it silently: no reply, logged at DEBUG only, and it changes no state. Through the Pages origin, Cloudflare closes a WebSocket idle for 100 s; during a long feedback stage nothing else may cross the socket.

**Ending semantics:** the user's End button and a dropped socket end the interview as `ABORTED`; inactivity ends it as `CANCELLED`. Both save every grade that lands (≤ `GRADE_TIMEOUT_S`), run no final analysis, and write no report row. Only `COMPLETE` has a report; the room shows the ended/cancellation screen otherwise, listing per-question rows from `GET /api/interviews/{id}/questions`.

### REST (`backend/app/routes/api.py`, prefix `/api`)

Bearer Supabase JWT on every route. `GET/POST /banks`, `DELETE /banks/{id}`, `GET/POST /rubrics`, `DELETE /rubrics/{id}`, `POST /interviews {bank_id, rubric_id, rubric_edits?}` → `201 {id}` where `rubric_edits` is a diff list `[{id, name?, description?, weight?}]` applied to the chosen rubric and validated (unknown id → 422), `GET /interviews?limit=&before=` → list (bounded, keyset), `GET /interviews/{id}` → row (`status`, `bank_snapshot`, `rubric_snapshot`, timestamps), `GET /interviews/{id}/questions` → `QuestionResult[]`, `GET /interviews/{id}/report` → `Report` (404 until COMPLETE). `Report.criteria` is keyed by criterion id. Errors: `{"detail": "..."}`.

**List limits (AMI-63, pinned 2026-11-05):**
- `GET /api/questions` takes `limit` from 1 to **1000** (`QUESTIONS_MAX_LIMIT`, Supabase's default max rows). The default is 100; 1001 or more returns 422.
- One `?limit=1000` call returns the whole library, newest first: today 245 starters plus the caller's own questions.
- Every other list endpoint keeps `MAX_LIMIT` = 200.
- **Known limit:** the `before=<created_at>` cursor is `created_at` alone, so rows sharing a timestamp at a page boundary are skipped. Nothing should page through the full library with it; ask for `limit=1000` instead.

### Interview types and `GET /api/ask-questions` (AMI-64, pinned 2026-11-05)

**The four interview-type tags** (`INTERVIEW_TYPES` in `backend/app/interview_model.py`, in this display order): `pd-interview`, `resident-interview`, `faculty-interview`, `chair-interview`. They are ordinary tags, so `GET /api/questions?tag=` and `GET /api/interviews?tag=` filter by them as by any tag.
- **Starter interviews:** after migration 0008, every residency starter interview has exactly one (14 `pd-interview`, 2 `faculty-interview`, 1 `resident-interview`, 1 `chair-interview`). "General interview" has none. A user's own interviews have one only if the user added it.
- **The IMG Residency Template:** the starter interviews tagged `img-residency-template` (`GET /api/interviews?tag=img-residency-template`). There are exactly four, one per type, and newest-first lists return them in this order:
  1. "IMG Residency Template: PD interview"
  2. "IMG Residency Template: resident interview"
  3. "IMG Residency Template: faculty interview"
  4. "IMG Residency Template: chair interview"
  - Their tags are `[residency, img, img-residency-template, <type>]`, and each has 6 questions on the "Residency interview" rubric.
  - They are the oldest starters, so in the full list they come last. Group them by the tag rather than by position.
- **Starter questions:** every residency starter question has one or more (130 / 87 / 113 / 28 of the 241). The 4 general questions have none.
- **The display label** for "Questions you could ask the …": `pd-interview` → program director, `resident-interview` → residents, `faculty-interview` → faculty, `chair-interview` → chair.

**`GET /api/ask-questions?who=<type>`**, signed in (401 without a token):
- **Response:** `200 [{id: int, text: str, who: [type, …]}]`, in curated order (ascending `id`; today 66 rows, under the 200 cap). `who` lists the interviews in which to ask it, with 1 to 4 types in the order above.
- **The filter:** `who` is optional. Omitted or empty, it returns all rows. A known type returns the rows whose `who` contains it (today pd 43, resident 52, faculty 9, chair 2). Any other value, including a different case, returns `422 {"detail": "who must be one of: …"}`.
- **The data:** read-only starter content, the same for every user. The table is `public.ask_questions`, with RLS on and a select-only policy for `authenticated`; nobody writes it through the Data API. The content is in `docs/content/interview-types.md`.

### Report data for the redesign (AMI-43, pinned 2026-10-25)

`GET /api/sessions/{id}/report` returns the `Report`. All new fields are additive: v3 reports load with their defaults, and nothing below needs a migration.

```jsonc
{
  "interview_id": "…", "session_id": "…",            // same value
  "overall_score": 3.4, "criteria": {"structure": 3.2},
  "prompt_version": "analyze-v4",                      // "analyze-v3" on older reports
  "interview_summary": "…", "progress": {…} | null, "deltas": {…},   // AMI-41, unchanged
  "questions": [ /* QuestionResult[], unchanged (grade, metrics, …) */ ],
  "analysis": {
    "summary": "…", "strengths": ["…"], "say_more": ["…"], "avoid_saying": ["…"],
    "spoken_feedback": "…", "interview_summary": "…", "progress": {…},
    "improvements": [                                  // at most 3, most important first
      {
        "text": "Finish every answer with a measurable result",   // the title
        "how_to_fix": "…", "question_ids": ["1", "4"],              // kept for older readers
        "why": "One sentence on why it matters.",                    // "" on v3 reports
        "quote": "The result was not bad, in my opinion.",           // verbatim, or "" (dropped
                                                                     //   when not in a transcript)
        "steps": ["…", "…"],                                         // 1–3 on v4, [] on v3
        "stronger_version": "1–3 sentences from the candidate's own material.",  // "" on v3
        "status": "new" | "repeated" | "improving"                   // "new" on v3 / first attempt
      }
    ],
    "criterion_notes": {"<criterion_id>": "One sentence."},          // {} on v3
    "question_notes": {"<question_id>": "One-line verdict."}         // {} on v3
  },
  "delivery_summary": {                                // computed at read time from questions[].metrics
    "words_per_minute":       {"value": 141.2 | null, "band": "good" | "watch" | null, "good_min": 130, "good_max": 160},
    "fillers_per_100_words":  {"value": 4.1 | null,   "band": …, "good_min": null, "good_max": 3},   // good: under 3
    "average_answer_seconds": {"value": 51.0 | null,  "band": …, "good_min": 45, "good_max": 90},
    "time_to_first_word_s":   {"value": 1.6 | null,   "band": …, "good_min": null, "good_max": 3},   // good: up to 3
    "followups_needed":       {"value": 3, "of": 4,   "band": …}  // questions that needed a follow-up; watch above half
  },
  "practise_next": [                                   // computed at read time; up to 3, may be []
    {"question_id": 12, "text": "…", "tags": ["leadership"], "targets": 0 | null}
  ]                                                    // targets: 0-based index into analysis.improvements
}
```

- `band` is null when there is no data (for example, no answered question). The thresholds live in `backend/app/delivery.py`.
- `practise_next` takes questions from the caller's library (their own plus starters) that were not asked in this session, matched by id and by text. They are ranked by tag overlap with the questions named in `analysis.improvements[].question_ids`, then by tag overlap with the lowest-scoring questions, then newest first.
- `GET /api/questions` rows gain `used_in`: the number of the caller's own interviews that contain the question.
- `GET /api/interviews` rows carry `attempts` (all of the caller's sessions of that interview) and gain `best_score`: the highest `overall_score` among the caller's completed sessions, or null.

### Improvement tracks and `GET /api/me/progress` (AMI-44, pinned 2026-10-26)

Report additions (additive; v1, v3 and v4 reports load as before):

- Every `analysis.improvements[]` item has `id`, a stable id: `"<session_id>:<index>"`. It is stored on analyze-v5 reports and derived the same way when older reports are read.
- Each item also has `continues`: the id of the earlier improvement it carries on, or null.
- `status` (`new | repeated | improving`) now considers every earlier session. It is `new` exactly when `continues` is null.
- `prompt_version` is `"analyze-v5"` on new reports.

`GET /api/me/progress` is computed at read time over the caller's completed sessions (the newest 200):

```jsonc
{
  "timeline": [                                       // completed sessions, oldest first
    {"session_id": "…", "ended_at": "2026-10-24T…", "interview_id": 1 | null,
     "title": "General interview", "overall_score": 2.6 | null,
     "criteria": [{"id": "structure", "name": "Structure", "score": 2.5}]}  // names from the
  ],                                                   // session's rubric snapshot (id if none)
  "threads": [                                         // open first, then improving, then resolved;
    {                                                  // newest last_seen first within a status
      "id": "<id of the thread's first improvement>",
      "area": "Finish every answer with a measurable result",   // the latest improvement's text
      "status": "open" | "improving" | "resolved",
      "first_seen": "2026-10-24T…", "last_seen": "2026-10-26T…",
      "sessions": [                                    // oldest first, one per appearance
        {"session_id": "…", "ended_at": "…", "interview_id": 1 | null, "title": "…",
         "improvement_id": "<session_id>:<index>", "text": "…", "status": "new" | "repeated" | "improving"}
      ]
    }
  ]
}
```

- **Threads.** An improvement with `continues` joins the thread of the improvement it continues; one without starts a new thread.
- **Status.** A thread is `resolved` when a later session judged its latest improvement addressed ("yes") and did not continue it. It is `improving` when the latest later judgement was "partly", or when its latest improvement's own status is `improving`. Otherwise it is `open`.
- **Judgements.** These come from each analysis's `progress.addressed_previous_improvements`, matched by `id` on analyze-v5 reports and by text on older ones.

### `tracking` on the report (AMI-45, pinned 2026-10-26)

`GET /api/sessions/{id}/report` gains `tracking`. It is computed at read time from the caller's completed sessions up to and including this one, ordered by start time, so an old report shows the tracking as of its own date. Older backends send no `tracking`, so the UI hides the section when it is missing.

```jsonc
"tracking": {
  "sessions_compared": 5,            // earlier completed sessions (the timeline without this one)
  "interviews_compared": 3,          // distinct interviews across the timeline, this one included
  "timeline": [                      // oldest first; this session last, with "current": true
    {"session_id": "…", "ended_at": "2026-10-23T…", "interview_id": 1 | null,
     "title": "General interview", "overall_score": 2.9 | null, "current": false}
  ],
  "improved": [Thread],              // resolved or improving as of this session (resolved first)
  "not_improved": [Thread],          // still open and seen before this session (most sessions first)
  "new": [Thread]                    // first seen in this session (in this report's order)
}
// Thread:
{
  "id": "<id of the thread's first improvement>",
  "area": "Finish every answer with a measurable result",     // the latest improvement's text
  "status": "resolved" | "improving" | "open",
  "detail": "Resolved. Last came up on 23 Oct.",             // one line, built in code
  "evidence": "Two of four answers ended with a number." | null,  // the latest judgement's evidence
  "seen": 5, "of": 6,                                        // sessions it came up in / timeline length
  "interviews": 2,                                           // distinct interviews it came up in
  "session_ids": ["…"],                                      // oldest first: a filled dot per entry
  "improvement_index": 0 | null,     // index into this report's analysis.improvements when raised here
  "first_seen": "…", "last_seen": "…"
}
```

The `detail` lines are built in code:
- Resolved: "Resolved. Last came up on {d Mon}."
- Improving: "Improving." followed by the evidence, or by "Came up in N of M sessions." when there is no evidence.
- Not improved: "Came up in N of M sessions", with ", across K interviews" when K > 1, then the evidence if any, then "See area {index+1} below." when this report raised it.
- New: "New this session." followed by "See area {index+1} below."

`analysis.progress.summary` (the model's text, now written across every earlier session) stays the paragraph under the chart. `GET /api/me/progress` remains, unused by the UI.

### `GET /api/rtc/config` and the deploy settings (AMI-53, pinned 2026-10-29)

`GET /api/rtc/config` (JWT; 401 without) returns the ICE servers for the browser's `RTCPeerConnection`, with `Cache-Control: no-store`:

```jsonc
{"ice_servers": [{"urls": ["stun:stun.l.google.com:19302"]},
                 {"urls": ["turn:…"], "username": "…", "credential": "…"}]}   // username/credential only when set
```

- It is the same list aiortc gathers with: `ICE_SERVERS`, a JSON list of `{urls, username?, credential?}`. Empty means `[{"urls":["stun:stun.l.google.com:19302"]}]` with `ENV=production` and `[]` otherwise.
- `CORS_ORIGINS` is a comma-separated list of origins. The default is `http://localhost:5173,http://127.0.0.1:5173`; production requires https.
- `ENV=production` refuses `DEV_ROOM=1` and `LM_FAKE=1` at startup and serves no `/docs`.
- The VM setup is in `deploy/README.md`: Docker, Caddy, DuckDNS, and UDP 32768-60999 for WebRTC.

### `POST /api/client-logs` (AMI-56, pinned 2026-10-31)

The browser's verbose log, sent over HTTPS (never over the WebSocket, because the failures that matter happen before it opens). It works directly against the backend and through the Pages proxy (`/api/*`). CORS allows the `CORS_ORIGINS` as for every route.

**Auth is optional, and the call never answers 401.**
- The token comes from `Authorization: Bearer <JWT>`, or from the body's `token` field. `navigator.sendBeacon` can't set headers, so the body field is for it.
- With no token, or one that fails verification, the call is **anonymous**. A bad token's reason goes to the server log; the token itself never does.

**Request.** `Content-Type: application/json`, or `text/plain` (what `sendBeacon` sends for a string). Body:

```jsonc
{
  "page_id": "k3J9xQ2a",            // required: 1-64 of [A-Za-z0-9_-], random per page load
  "session_id": "<uuid>",            // optional: the interview session this page belongs to
  "route": "/sessions/<id>/room",    // required: the page's path, no query string (max 200 characters)
  "token": "<JWT>",                  // optional: only when the Authorization header can't be sent
  "lines": [                         // 1-500 lines (anonymous: 1-100)
    {"t": "2026-10-31T10:00:00.123Z", "ms": 1234, "area": "ws", "level": "info", "msg": "open 182ms"}
  ]
}
```

The line fields:
- `t`: ISO time, at most 40 characters.
- `ms`: optional, milliseconds since page load.
- `area`: 1-16 of `[a-z0-9_-]`; anything else is stored as `page`.
- `level`: `debug`, `info`, `warn` or `error`; anything else is stored as `info`.
- `msg`: text, capped at 2,000 characters.

**Answers.**

| Status | When |
|---|---|
| `204` | stored (empty body) |
| `413` | the body is over 128 KB (anonymous: 32 KB), or there are too many lines |
| `422` | `{detail}` on a malformed body |
| `429` | over the rate limit: 30 requests a minute per user, 10 a minute per client IP for anonymous callers, with `Retry-After` |

A `session_id` that isn't the caller's is not an error: those lines go to the daily file.

**Storage, under `LOG_DIR`.**
- **The caller's own session:** `interviews/<stem>.client.log`, beside that interview's `<stem>.log` and `<stem>.summary.json`. Whichever file is created first fixes the stem, `<YYYY-MM-DDTHH-MM-SS>_<session_id>`, and the other reuses it.
- **Anything else** (anonymous callers, no `session_id`, someone else's session): `client/<YYYY-MM-DD>_<user id|anon>.log`, by UTC date.
- **Format:** each request writes a header line, then one line per entry:
  ```
  --- page=<page_id> route=<route> user=<id|anon> ip=<ip> ua=<user agent> lines=<n>
  <t> +<ms>ms <LEVEL> [<area>] <msg>
  ```
- **Size:** a file stops at 5 MB, with one `--- capped at 5 MB` marker; later lines are dropped and the server logs a warning.

**Sanitising, on the server, before writing.**
- Control characters are stripped. A newline inside `msg` becomes a `    | ` continuation line, so a message can't forge a header.
- `Bearer …`, JWT-shaped strings, `sb_secret_…` and the values of `token=`, `access_token=`, `refresh_token=`, `password=` and `"token":` are replaced with `[redacted]`.
- The client should never send these in the first place; this is the second line of defence.
- Each request gets one `[clog]` line in the server log: user, page, lines stored, and the file name.

**Related server logs (AMI-56).**
- **`[http]`:** one line per request with method, path (no query values), status, ms, user id once known and client IP. Errors add the `detail`, for example the 401 reason. Headers and tokens are never logged.
- **`[ws]` and `[rtc]`:** carry connect, auth, close and ICE/DTLS detail. The per-interview `summary.json` gains `client` (see `app/call.py` `ConnInfo.summary`):

```jsonc
"client": {
  "user_agent": "…", "origin": "https://…pages.dev",
  "log_file": "<stem>.client.log", "log_file_present": true,
  "ws": {"accept_ms": 3, "auth_ms": 41, "pings": 12},
  "rtc": {"offer_ms": 380,            // WebSocket connect → offer received
          "answer_ms": 95,             // offer → answer sent (includes ICE gathering)
          "ice_connected_ms": 640, "connected_ms": 700,                // offer → ICE connected / peer connected
          "first_audio_in_ms": 720, "first_audio_out_ms": 1650,        // offer → first frame each way
          "selected_pair": "host/udp → srflx/udp",
          "local_candidates": {"host": 2, "srflx": 1}, "remote_candidates": {"srflx": 1, "host": 2}}
}
```

### Frontend env

`PUBLIC_SUPABASE_URL`, `PUBLIC_SUPABASE_ANON_KEY`, `PUBLIC_API_URL` (e.g. `http://localhost:8000`), `PUBLIC_WS_URL` (e.g. `ws://localhost:8000/ws/call`).

### Logging (every actor, every model call)

`backend/app/log.py` exposes `get_logger(actor: str) -> logging.Logger` and `setup_logging()` (called by `main.py`, the CLI and `mic_client.py`). Format, one line per event, to stderr:

```text
2026-10-22 14:03:11.482 INFO  [brain] q=2/5 action=follow_up relevant=True check=812ms flow=905ms say="Could you say how the counters are shared?"
2026-10-22 14:03:11.483 INFO  [lm]    CheckOutput attempt=1 ok 812ms (audio=4.2s, temp=0.2)
2026-10-22 14:03:10.671 INFO  [lm]    CheckOutput attempt=1 start model=gemini-2.5-flash parts=2
2026-10-22 14:03:18.009 INFO  [live]  turn=4 eos→tool_call=640ms ack=1 off_script=0 fidelity=0.97
2026-10-22 14:03:18.010 INFO  [ws]    interview=… event=progress position=3 total=5
2026-10-22 14:03:18.011 INFO  [cli]   step=grade q=rate-limiter 2310ms
```

Actors: `lm`, `brain`, `live`, `ws`, `db`, `cli`, `mic`. `LOG_LEVEL` env (default `INFO`; `DEBUG` also logs full prompts and raw model JSON).

`lm/client.call` wraps every attempt in `time.perf_counter()` and logs start, ok/fail with duration, attempt number, schema name, temperature and audio seconds. It also returns timing: `call()` returns the model object, and `call_timed()` returns `(model, LMTiming(ms, attempts))`; Check ∥ Flow and grading use `call_timed` so the Brain can log both durations and the CLI can print a timing table at the end. The Brain logs every state transition, every `next_line` decision, grading start/finish per question, and the final score computation. The CLI prints a per-step timing table and the report JSON.

### Test overrides

`INACTIVITY_WARN_S` and `INACTIVITY_CANCEL_S` are read from env so e2e can shorten them (e.g. 5 / 10). `LM_FAKE=1` makes `lm/client.call` return canned outputs from `backend/tests/fakes/lm.py`, so the WebSocket and e2e suites can run without Vertex AI; the Live session itself has no fake (e2e needs real Gemini Live).

---

## Implementation Plan Adjustments (vs. the overview's 7 deliverables)

**Plan Created:** 2026-10-22

### Tickets Added
- AMI-26 apply latency recommendations — from the AMI-24 report (2026-10-23): live-path thinking budget, token/TTFB logging, transcript-mode Check calibration, VAD A/B.
- AMI-25 transcript-first Check/Flow — owner decided (2026-10-23) to feed Live's input transcript to the thought processes instead of audio, with audio fallback for Check and audio kept for grading; plus speculative Flow.
- AMI-24 latency analysis — owner asked (2026-10-22) for a measured plan to cut Check/Flow/Live response time, driven by the per-interview log files.
- AMI-23 WebRTC audio transport — owner decided (2026-10-22) that browser audio must use WebRTC, deviating from the document's WebSocket audio. Signaling and events stay on the WebSocket; `playback_done` becomes server-derived.
- AMI-22 dev room — owner asked for a very basic frontend to test the loop before the SvelteKit app exists (2026-10-22).
- AMI-01, AMI-02 scaffolds — the overview assumes a project exists; the directory is empty.
- AMI-21 sign-off — the Definition of Done needs a ticket that owns README/DECISIONS/QA_REPORT.

### Tickets Split
- Deliverable 2 → AMI-04, AMI-05, AMI-06, AMI-07 (client+prompts, thought processes, brain+scoring, CLI).
- Deliverable 3 → AMI-08, AMI-09, AMI-10 (Call/tools/prompt, bridge+gate, mic client).
- Deliverable 4 → AMI-11 (backend), AMI-12, AMI-13 (frontend).
- Deliverable 6 → AMI-15, AMI-16 (backend), AMI-17, AMI-18 (frontend).
- Deliverable 7 → AMI-19 (e2e), AMI-20 (calibration).

### Decisions pre-recorded for DECISIONS.md
- Raw PCM is wrapped as WAV for `generate_content` audio parts.
- `LM_FAKE=1` fake for non-Live model calls in tests.
- WebSocket auth failure closes with code 4401.
- REST lives under `/api`, WebSocket at `/ws/call`; JWT check shared in `app/auth.py`.
- End button / dropped socket → `ABORTED`, inactivity → `CANCELLED`; neither runs the final analysis or writes a report (overview: "saves whatever was graded"). `GET /api/interviews/{id}/questions` serves the ended/cancellation screens.
- `rubric_edits` on `POST /api/interviews` is a per-criterion diff list, not a full rubric.
- `TurnComplete` carries `output_transcript`; `Brain.next_line` takes `timing: AnswerTiming` (from `lm/grade.py`) for delivery metrics.
- Check failure after retries → treated as `move_on` with `relevant=True` (answer kept for grading); `finish()` called from SESSION closes the open question first (both from AMI-06).
- The e2e bank has exactly 2 questions so the completion spec finishes in under 5 minutes.
- Build order changed to Track A (core loop first) at the owner's request; per-actor logging and timed LM calls are a hard requirement from AMI-01 on.

### New Dependencies
- See the Execution Order table; all are blocked-by links derived from module imports.

---

## Document Links

- **Overview Document:** `ai-mock-interviewer-build-2.md`
- **Tickets:** `tickets/AMI-01.md` … `tickets/AMI-21.md`

### Wave 9: Product completion (2026-10-24)

The interview loop was accepted by the owner on 2026-10-24. This wave makes the real app usable end to end for a new user.

| Ticket | Summary | Agent |
|---|---|---|
| AMI-32 | Mandatory name | Backend + Frontend |
| AMI-33 | Staged bank format in the app | Frontend |
| AMI-34 | Shared starter bank and rubric | Backend (migration, API) + Frontend (badge, preselect); migration applied 2026-10-24 via the Supabase connector |
| AMI-35 | Interview history on the home page | Frontend (+ Backend if the list lacks the score) |
| QA | e2e specs for the four items (written, not run: real-stack e2e opens Gemini Live sessions, so **the owner runs it**) | QA, after both |

**Owner rule (2026-10-24, corrected):** no real Gemini or Gemini Live calls by the Manager or any agent; Supabase calls are allowed. Agents hand the owner the exact command for anything that calls Gemini.

### Wave 10: Accounts, build-your-own interviews, meeting room, progression (2026-10-24)

Design and API contract: docs/wave10-product.md.

| Order | Backend | Frontend |
|---|---|---|
| 1 | AMI-37 data model + API (migration 0003 applied 2026-10-25) | AMI-40 room UI, AMI-36 sign-up UI |
| 2 | AMI-36 profile backend, AMI-38 persona, AMI-40 done_answering | AMI-39 builder (against the pinned API) |
| 3 | AMI-41 analysis + progression | AMI-41 report and progress UI |
| 4 | QA specs for the wave (the owner runs real-stack e2e) | |
