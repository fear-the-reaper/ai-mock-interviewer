Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md
Branch: `deploy` (from `main`)

# AMI-54: Frontend deployable on Cloudflare Pages (3 pts)

## Summary

Owner, 2026-10-29: the frontend goes to **Cloudflare Pages** at `<project>.pages.dev`, built from GitHub. The backend is at an HTTPS DuckDNS name (AMI-53). Today the browser's WebRTC uses `iceServers: []` (same host only), and the app uses `adapter-auto`.

**Owner: Frontend.** Load these skills first: `fullstack-dev-skills:typescript-pro`, `cloudflare:cloudflare`. Use `cloudflare:wrangler` only for local build checks; no deploys.

## Acceptance Criteria

- [ ] **Adapter:**
  - Switch to `@sveltejs/adapter-cloudflare`, the version that matches SvelteKit 3, explicitly.
  - `npm run build` produces the Pages output.
  - No server code depends on Node-only APIs.
  - Record the build settings for Pages: root `frontend`, build command, output directory, and `NODE_VERSION`.
- [ ] **ICE servers:**
  - The room fetches the ICE servers from `GET /api/rtc/config` (AMI-53) before creating the peer.
  - If that fails, it falls back to `[]` locally and to Google STUN in production, and logs which one it used.
  - `rtc.ts` no longer hardcodes `iceServers: []`.
- [ ] **Production config:** `PUBLIC_API_URL` and `PUBLIC_WS_URL` point at `https://<name>.duckdns.org` and `wss://…`. Mixed content is impossible: an https page never calls http or ws.
- [ ] **Auth on the Pages domain:** sign-in, the email confirmation (`/auth/confirmed`) and `/reset-password` all work. List the exact Supabase Site URL and Redirect URLs the owner sets.
- [ ] **Invite-only UX:**
  - When Supabase rejects a sign-up because sign-ups are disabled, the sign-up page says "Sign-up is by invitation for now." instead of a raw error.
  - The invited user can set a password through the invite link. Reuse the AMI-47 set-password flow, and handle the invite link type.
- [ ] **`frontend/README.md` "Deploy to Cloudflare Pages":**
  - connect the GitHub repo, with root `frontend` and the build settings above;
  - the env vars per environment (production and preview), with `PUBLIC_*` only and no secrets;
  - custom domain later.
- [ ] **Tests:**
  - unit tests for the ICE config fetch and its fallback, and for the invite-only message and invite link handling;
  - `npm run check`, `npm run lint`, the unit tests, `test:layout`, `npm run build` and the secrets check all green.
- [ ] No deploys or cloud calls by agents. One DECISIONS.md line per choice. Report the owner's exact Pages and Supabase settings.
