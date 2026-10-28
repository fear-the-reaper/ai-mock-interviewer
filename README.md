# AI Mock Interviewer

A voice mock-interview app. The candidate talks to an interviewer in the browser; the interviewer asks questions from a question bank, follows up where an answer is thin, and at the end produces a written report scored against a weighted rubric: an overall score out of 5, a bar per criterion, a card per question with transcript, covered and missed key points, what to say and avoid, delivery metrics and an improvements list.

Specification: [`ai-mock-interviewer-build-2.md`](ai-mock-interviewer-build-2.md). Plan and status: [`IMPLEMENTATION_PLAN.md`](IMPLEMENTATION_PLAN.md). Every open choice and deviation: [`DECISIONS.md`](DECISIONS.md). QA sign-off: [`QA_REPORT.md`](QA_REPORT.md). Project rules for agents: [`CLAUDE.md`](CLAUDE.md).

## How it works

Each interview runs two actors that share one `Call` object:

- **Live** (`gemini-3.8-live`) hears the candidate, detects when an answer ends, and speaks. It never decides what to say: before every reply it calls the `next_line` tool, and a server-side output gate drops any audio it produces without that call.
- **The Brain** answers `next_line`. On each answer it runs **Check** (relevant? follow up, clarify or move on?) on Live's transcript, with **Flow** (the next question, reworded to fit the conversation) precomputed while the candidate talks. When a question closes, **grading** runs in the background on the answer audio. At the end one **final analysis** call writes the report text. All scores are computed in code from the rubric weights; models only return scores and text.

Audio travels over **WebRTC** between browser and backend; signaling and events use a WebSocket. Supabase stores banks, rubrics, interviews, graded questions and reports, with row-level security. Details: [`backend/README.md`](backend/README.md) and the spec.

## Repository layout

```text
backend/            FastAPI app (Python 3.12): Live bridge, Brain, model calls, REST, WebSocket, WebRTC
  app/              see backend/README.md › Layout
  samples/          question banks and rubrics (general-purpose and backend-engineering)
  supabase/         SQL migration
  scripts/          mic client, latency report, calibration clip synthesis
  logs/interviews/  one log + timing summary (+ report) per interview (git-ignored)
frontend/           SvelteKit 3 app: sign-in, banks, rubrics, new interview, room, report
tests/e2e/          Playwright suite against the real stack
calibration/        graded answer clips with expected score ranges
docs/               latency report
tickets/            one self-contained file per work item (AMI-NN)
scripts/            check_secrets.sh
```

## Prerequisites

- Python 3.12 and [uv](https://docs.astral.sh/uv/); Node 20+ and npm.
- A Google Cloud project with the Vertex AI API enabled, and Application Default Credentials.
- A Supabase project.
- For the terminal mic client: PortAudio (`sudo apt install libportaudio2`).
- For e2e: Playwright's Chromium (`npx playwright install chromium`).

## Setup

**1. Install.**

```bash
make backend-install                 # backend/.venv with app + dev tools
make frontend-install                # frontend/node_modules
cd backend && uv pip install --python .venv/bin/python -e ".[mic]"   # only for make mic
```

**2. Vertex AI.**

```bash
gcloud auth application-default login --no-launch-browser   # on WSL: paste the redirected URL back
gcloud auth application-default set-quota-project <your-project>
gcloud services enable aiplatform.googleapis.com cloudresourcemanager.googleapis.com --project <your-project>
```

On WSL there is no browser inside Linux, so use `--no-launch-browser`: open the printed URL on Windows, sign in, and paste the final `localhost:8085/...` URL from the address bar back into the terminal. The backend reads the ADC file directly and does not call `gcloud` at runtime.

**3. Supabase.** Create a project; apply `backend/supabase/migrations/0001_init.sql` in the SQL editor (or `supabase db push`); enable Email under Authentication → Providers. Steps and key locations: [`backend/README.md`](backend/README.md) › Supabase setup.

**4. Environment files.** Both are git-ignored; never commit values (`CLAUDE.md` rule 1, enforced by `make test`). Copy the matching block of [`.env.example`](.env.example) into each.

| File | Variable | Purpose |
|---|---|---|
| `backend/.env` | `GOOGLE_CLOUD_PROJECT` | Vertex AI project |
| | `GOOGLE_CLOUD_LOCATION` | Live session region, e.g. `us-central1` |
| | `LM_LOCATION` | Flash call location; `global` for Gemini 3.x Flash |
| | `LM_MODEL` | Flash model for Check, Flow, grading, analysis (`gemini-3.6-flash`) |
| | `LIVE_MODEL` | `gemini-3.8-live` |
| | `SUPABASE_URL` | Supabase project URL |
| | `SUPABASE_SECRET_KEY` or `SUPABASE_SERVICE_KEY` | server-only Supabase key |
| | `SUPABASE_JWT_SECRET` | legacy HS256 secret; optional when the project uses JWT signing keys |
| `frontend/.env` | `PUBLIC_SUPABASE_URL` | Supabase project URL |
| | `PUBLIC_SUPABASE_ANON_KEY` | publishable key (`sb_publishable_…`) or legacy anon key |
| | `PUBLIC_API_URL` | backend REST base, default `http://localhost:8000` |
| | `PUBLIC_WS_URL` | interview socket, default `ws://localhost:8000/ws/call` |

Tunables (inactivity timers, VAD silence, timeouts, decision deadline, transcript-first and speculative Flow switches, logging) are listed with defaults in [`backend/README.md`](backend/README.md) › Configure and in `.env.example`.

## Running

| Command | What it does |
|---|---|
| `make test` | Secrets scan, backend pytest (no network; model calls are faked), frontend vitest |
| `make cli` | Text-only interview from WAV clips in `backend/clips/` against real Vertex: decisions, grading, scores, final analysis; timing table on stderr, report JSON on stdout |
| `make mic` | Spoken interview from the terminal with local mic and speakers; no frontend or Supabase |
| `make dev-room` | Backend with the plain-HTML dev room at `http://localhost:8000/dev` (no sign-in, sample bank), auto-reload |
| `make dev-room-stable` | Same without auto-reload; use it for a test round while code is changing |
| `make dev` | Backend on 8000 and the SvelteKit app on 5173; sign in at `/login`, add a bank and rubric, start at `/interviews/new` |
| `make e2e` | Playwright suite against a running stack (see below) |
| `make calibrate` | Regrades the calibration clips with real models; fails if any score leaves its range. Run after every prompt change |
| `make latency-report` | Markdown latency baseline from the per-interview logs; no model calls |

`make e2e` starts nothing itself. Run the backend with the suite's settings and the frontend first:

```bash
cd backend && DEV_ROOM=0 LM_FAKE=1 INACTIVITY_WARN_S=15 INACTIVITY_CANCEL_S=30 .venv/bin/uvicorn app.main:app --port 8000
cd frontend && npm run dev -- --port 5173
make e2e
```

`LM_FAKE=1` keeps Check, Flow and grading canned and free; Live and Supabase are real. Variables and the reason for the 15/30 s timers: [`tests/e2e/README.md`](tests/e2e/README.md).

Use headphones for spoken interviews; echo cancellation is on, but the speakers can still reach the mic.

## Logs

Every actor logs to stderr with a prefix (`[live]`, `[brain]`, `[lm]`, `[ws]`, `[rtc]`, `[db]`). Every interview also writes, under `backend/logs/interviews/`:

- `<time>_<id>.log`: that interview only, at DEBUG level;
- `<time>_<id>.summary.json`: wait after each answer (avg / median / p90 / max), Check and Flow times, grading and analysis times, Live end-of-speech → tool call, tool response → first audio, off-script turns, fidelity, re-deliveries, per-question rows;
- `<time>_<id>.report.json`: the final report, when the interview completes.

How to read them: [`backend/README.md`](backend/README.md) › Dissecting an interview. Latency findings: [`docs/latency-report.md`](docs/latency-report.md).

## More

- Backend guide, settings, troubleshooting: [`backend/README.md`](backend/README.md)
- Frontend pages and room: [`frontend/README.md`](frontend/README.md)
- e2e suite and bugs it found: [`tests/e2e/README.md`](tests/e2e/README.md), [`tests/e2e/BUGS.md`](tests/e2e/BUGS.md)
- Latency analysis: [`docs/latency-report.md`](docs/latency-report.md)
