# AI Mock Interviewer — project rules

Read with `IMPLEMENTATION_PLAN.md` (plan, shared contracts, status), `tickets/AMI-NN.md` (self-contained work items), `DECISIONS.md` (every open choice and what was picked), `backend/README.md` (setup and how to run).

## Rules

1. **No hardcoded credentials anywhere in the codebase.** No API keys, tokens, passwords, JWT secrets, service keys, private keys or `.env` contents in source, tests, fixtures, tickets, docs, scripts, logs or commit messages. Secrets come only from the process environment or git-ignored `backend/.env` / `frontend/.env` (and, on the deploy VM, `deploy/.env.production`); `.env.example` holds names and placeholders only. Test code uses obviously fake values under 16 characters or fixtures generated at runtime. Logs must never contain bearer tokens or keys (third-party DEBUG output is filtered for this reason). `scripts/check_secrets.sh` runs as part of `make test` and must stay clean.
2. **Team roles.** The Manager (the main Claude Code session) plans, diagnoses, files bugs with repro steps, reviews and records decisions; it writes no product code. Backend agents own `backend/`, Frontend agents own `frontend/`, QA owns `tests/e2e/` and `calibration/`.
3. **The architecture document is the spec** (`ai-mock-interviewer-build-2.md`). Where it is explicit, follow it exactly; where it is silent, pick the simplest option and add one line to `DECISIONS.md`. Deviations the owner ordered (WebRTC transport, state-driven `next_line`, server-side `playback_done`) are recorded there too.
4. **Every model call goes through `backend/app/lm/client.py`** with a timeout, retries and timing logs. The backend does all scoring arithmetic.
5. **Logging.** Every actor logs with its `[actor]` prefix; every interview also writes its own DEBUG file plus a timing summary under `backend/logs/interviews/`. New behaviour must be visible in those logs.
6. **Green before done.** `make test`, `ruff check app scripts tests`, `mypy app scripts` (backend) and `npm run check` / `npm run lint` (frontend) pass before a ticket is marked Done in `IMPLEMENTATION_PLAN.md`.
7. **Tracking is local.** No Jira or Confluence. Update the status tables in `IMPLEMENTATION_PLAN.md`.
8. **No Gemini or Live API calls by agents.** Only the owner makes real calls to Gemini (Flash, TTS) or the Gemini Live API (dev room, real-stack e2e, calibration, replays, `make cli`, `make mic`). Agents and the Manager use the fake LM and fake bridges, and hand the owner the exact command for anything that calls Gemini. Supabase calls are allowed (migrations, queries, advisors). `ALLOW_REAL_MODEL_CALLS=1` is set by the owner, never by an agent.
