Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md
Bug: tests/e2e/BUGS.md #20

# AMI-55: Same-origin edge proxy: the API and the WebSocket through the Pages domain (3 pts)

## Summary

On the deployed site, real browsers (Windows Firefox and Chrome, and a phone on mobile data) can call `https://ami-backend.duckdns.org/api/*`, but they cannot open `wss://ami-backend.duckdns.org/ws/call`. The same PC and IP can open it from WSL and from PowerShell (BUGS.md #20).

Make the browser talk only to the Pages origin, `https://ai-mock-interview-3he.pages.dev`. Cloudflare forwards to the VM server-to-server. WebRTC media is unchanged and stays direct, over UDP, to the VM.

## Acceptance Criteria

### Frontend

- [ ] **`src/hooks.server.ts` (Cloudflare runtime):** requests to `/api/*` and `/ws/call` are forwarded to `BACKEND_ORIGIN` before SvelteKit routing.
  - `BACKEND_ORIGIN` is a server-side env var, set in Pages as `https://ami-backend.duckdns.org`.
  - Method, body, query and headers are passed through, including `Authorization` and `Sec-WebSocket-*`.
  - Use the Workers global `fetch(new Request(upstream, request))`, so a WebSocket upgrade (101 with `webSocket`) is proxied as is.
  - Add `X-Forwarded-For` from `CF-Connecting-IP`.
  - Never log tokens or bodies.
- [ ] **Endpoints:** `PUBLIC_API_URL` is empty or same-origin, so `/api/...` is called relative to the page. The WebSocket URL is built from `location`: `wss://<host>/ws/call`. Keep localhost dev working exactly as now; set the endpoints through `.env` there. Update the https/wss guard from AMI-54 for same-origin use.
- [ ] **Keep-alive:** while the call socket is open, send `{"event":"ping"}` every 25 s, because Cloudflare closes idle WebSockets after about 100 s. Stop it on close.
- [ ] **Room log:** when the socket closes before opening, the room shows a clear error ("Couldn't connect to the interview server") instead of hanging on "joining…". The debug log records the close code.
- [ ] **Tests:** unit tests for the hook (an `/api` pass-through, a WebSocket upgrade pass-through, other paths untouched), the same-origin endpoint selection and the keep-alive timer. Verify locally with `wrangler pages dev` against a local backend, including a WebSocket through the proxy. `npm run check`, lint, the tests, `test:layout`, build and the secrets check all pass.
- [ ] **README:** the Pages env vars change. `BACKEND_ORIGIN` is new, `PUBLIC_API_URL` and `PUBLIC_WS_URL` are same-origin or empty, and Cloudflare's 100 s idle limit is noted.

### Backend

- [ ] `{"event":"ping"}` is accepted silently, logged at debug level only with no WARNING. It is pinned in the WebSocket protocol in Shared Contracts.
- [ ] `CORS_ORIGINS` keeps the Pages origin, which is harmless when calls are same-origin.
- [ ] uvicorn trusts `X-Forwarded-For` only from Caddy on localhost, so logs show the real client IP.
- [ ] Tests, ruff, mypy and the secrets check pass.

### Deploy (Manager)

- [ ] The Manager sets `BACKEND_ORIGIN` in the Pages project through the Cloudflare plugin and updates the `PUBLIC_*` values.
- [ ] Merge to `main`, push, and Pages redeploys.
- [ ] Pull and rebuild on the VM for the backend part. Also commit the Caddy HTTP/3-off change from the VM into `deploy/Caddyfile`.
- [ ] One real interview test, with the owner's approval.
