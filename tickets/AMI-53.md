Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md
Branch: `deploy` (from `main`)

# AMI-53: Backend deployable on a free GCP e2-micro VM (5 pts)

## Summary

Owner, 2026-10-29: deploy `main` now. The owner chose:
- the backend on Google Cloud's free e2-micro VM in us-central1, in the current project, signing in to Vertex through the VM's attached service account with no key file;
- no domain yet: the backend gets a free DuckDNS name with Caddy for HTTPS and WebSockets;
- the frontend on Cloudflare Pages (AMI-54);
- invite-only sign-up until billing ships.

Today the app only works with the frontend and backend on one machine:
- WebRTC uses no STUN or TURN: `RTCPeerConnection()` in `app/rtc.py`, and `iceServers: []` in the browser;
- CORS is hardcoded to localhost in `app/main.py`.

**Owner: Backend.** Load these skills first: `fullstack-dev-skills:fastapi-expert`, `fullstack-dev-skills:python-pro`, `fullstack-dev-skills:devops-engineer`, `fullstack-dev-skills:secure-code-guardian`.

## Acceptance Criteria

- [ ] **CORS from env:** `CORS_ORIGINS`, comma-separated. The default keeps today's localhost origins. Production sets the Pages URL.
- [ ] **ICE servers from env:** `ICE_SERVERS`, a JSON list of `{urls, username?, credential?}`.
  - The default is `[{"urls":"stun:stun.l.google.com:19302"}]` in production and `[]` locally, so dev keeps working as today.
  - The aiortc `RTCPeerConnection(RTCConfiguration(iceServers=…))` uses it.
  - `GET /api/rtc/config` (JWT) returns the browser's ICE list, so TURN credentials can later be issued server-side and never sit in the frontend bundle.
- [ ] **Behind 1:1 NAT:** confirm that aiortc gathers a server-reflexive candidate through STUN when the VM only sees its private IP (GCP's 1:1 NAT), and log the candidate types it gathers. aiortc can't pin a port range, so the deploy docs open a UDP range in the firewall. Document which range and why.
- [ ] **Deploy files under `deploy/`:**
  - **`Dockerfile`:** Python 3.12 slim with uv. aiortc and av wheels with no compiler at runtime. A non-root user and `/health` as the health check.
  - **`docker-compose.yml`:** the backend and Caddy, both with `network_mode: host` (WebRTC needs the host's UDP ports). A volume for `LOG_DIR` and for Caddy's data. `restart: unless-stopped`.
  - **`Caddyfile`:** `{$DOMAIN}` with automatic Let's Encrypt and `reverse_proxy localhost:8000`. WebSockets work.
  - **`.env.production.example`:** names and placeholders only. It sets `DEV_ROOM=0`, no `LM_FAKE`, `CORS_ORIGINS`, `ICE_SERVERS`, `LOG_DIR`, and the Supabase and Vertex settings, without the key file because the VM has a service account.
  - **`deploy/README.md`:** the owner's exact commands, which the owner runs:
    - the `gcloud` commands that create the e2-micro in us-central1 with a service account holding `roles/aiplatform.user`, and the firewall rules (TCP 80 and 443, plus the UDP range);
    - Docker install, a 2 GB swap file (the VM has 1 GB of RAM), the DuckDNS update cron, and `docker compose up -d`;
    - how to read logs and how to update to a new commit.
- [ ] **Production safety:**
  - At startup, refuse to run with `DEV_ROOM=1` when `ENV=production`.
  - Log the effective CORS origins and ICE server hosts, with no credentials.
  - Interview logs keep being written under `LOG_DIR`.
- [ ] **Tests:** CORS parsing, ICE config parsing and the `/api/rtc/config` shape, the production refusal of `DEV_ROOM=1`, and aiortc built with the configured ICE servers using a fake peer.
- [ ] No Gemini or Live calls and no cloud calls. The owner runs every gcloud and deploy command. `make test`, ruff, mypy and the secrets check are clean. One DECISIONS.md line per choice. Report back with the full list of the owner's commands.
