Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md
Related: BUGS.md #20 (production WebSocket failures were invisible from the browser side)

# AMI-56: Verbose client logs saved with each interview, and verbose server connection logs (5 pts)

## Summary

Owner, 2026-10-31: "add verbose logs in the frontend and in backend like we did for backend/logs".

Debugging bug #20 took long because only the server side was visible. The browser's view was missing: whether the socket opened, close codes, ICE and connection states, media errors. Every page, and above all the interview room, now keeps a verbose client log. It is shipped to the backend over HTTPS, not over the WebSocket, because the failures that matter happen before the socket opens. It is stored beside the interview's own log under `LOG_DIR/interviews/`.

## Acceptance Criteria

### Frontend

- [ ] **A client logger in `src/lib/clientlog.ts`.**
  - Each entry is a timestamped line, with an ISO time plus milliseconds since page load, a `[area]` prefix like the backend's actors, and a level. It mirrors to the console.
  - Entries are buffered in memory with a cap of 2,000 lines and 256 KB.
  - The buffer is flushed to the backend every 10 s, at once on an error or warning, and on `pagehide` or `visibilitychange` through `navigator.sendBeacon`, falling back to `fetch` with `keepalive`.
  - A random `page_id` per page load lets one session's flushes be stitched together.
- [ ] **What it logs.** Never tokens, passwords, emails, transcripts or full SDP.
  - **`[page]`:** user agent, platform, screen, language, the page's origin and route, online and offline changes, uncaught errors and unhandled rejections (message and stack).
  - **`[auth]`:** auth state events (SIGNED_IN, TOKEN_REFRESHED, SIGNED_OUT) with the token's expiry and "present" or "missing", never the token itself; `getSession` timing and whether it returned a session.
  - **`[api]`:** every API call, with method, path (no query values that matter), status, ms, and the error `detail` on 4xx and 5xx.
  - **`[ws]`:** URL host, constructed, open (ms), every close (code, reason, wasClean, ms since open), error, frames sent and received by `event` name, and the keep-alive.
  - **`[rtc]`:** ICE servers used (hosts only), local candidate types gathered and their count, `icegatheringstate`, `iceconnectionstate`, `connectionstate` and `signalingstate` changes, the selected candidate pair types (host, srflx or relay, protocol) from `getStats` once connected, DTLS state, inbound and outbound audio bytes every 10 s.
  - **`[media]`:** `getUserMedia` constraints and result, or the error name and message; device counts; the AudioContext state.
  - **`[room]`:** state, stage and phase transitions, the line shown, and the user's actions (Start, End, mic and camera toggles).
- [ ] **The room's existing `?debug=1` panel** shows the same log.
- [ ] **Tests** with mocks: the buffer caps, the flush triggers, redaction (a token-like string never leaves), the beacon fallback, and the WebSocket and RTC hooks producing the expected lines. All gates pass.

### Backend

- [ ] **`POST /api/client-logs`** (JWT optional; without one, `user=anonymous` and stricter limits). The body is `{page_id, session_id?, route, lines:[{t, area, level, msg}]}`.
  - **Validation:** at most 500 lines and 128 KB per request, and a per-user or per-IP rate limit (e.g. 30 requests a minute). Answer 204.
  - **Storage:** with a `session_id` the user owns, append to `LOG_DIR/interviews/<session's log stem>.client.log`. Otherwise append to `LOG_DIR/client/<YYYY-MM-DD>_<user|anon>.log`.
  - **Safety:** lines are sanitised (control characters stripped, length capped) and redacted again on the server (bearer and JWT patterns). Files rotate or cap at 5 MB.
  - **CORS:** this must work through the AMI-55 same-origin proxy, and directly as well.
- [ ] **More verbose server connection logs** in the usual `[actor]` style.
  - **`[http]` middleware:** for every API request, the method, path, status, ms, user id (once known) and client IP; and the 401 reason (the `detail`), never the token.
  - **`[ws]`:** every connect attempt with origin, user agent and client IP, the accept, the auth result, every close with code, reason and duration, and the ping count.
  - **`[rtc]`:** offer received, the answer's candidate types, ICE gathering and connection state changes, the selected pair, the DTLS state, and the first audio frame each way. Each line carries the interview id.
- [ ] **Summary:** the per-interview `summary.json` gains `client`: user agent, the client log file name, and the WebSocket and RTC timings (time to open, time to connect).
- [ ] **Tests:** the endpoint (limits, redaction, routing to a session or a daily file, the unauthenticated path), the middleware fields, and log lines for a fake RTC state flow. `make test`, ruff, mypy and the secrets check pass.

### Ops

- [ ] **`deploy/README.md`:** how to read and copy both logs from the VM, for example `docker compose exec backend ls /app/logs/interviews` and `docker compose cp …`. Also `scripts/pull_vm_logs.sh` (the owner or the Manager runs it, using gcloud) to copy `LOG_DIR` into a local, git-ignored `backend/logs/vm/`.
