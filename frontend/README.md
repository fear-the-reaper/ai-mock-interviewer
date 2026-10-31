# sv

Everything you need to build a Svelte project, powered by [`sv`](https://github.com/sveltejs/cli).

## Creating a project

If you're seeing this, you've probably already done this step. Congrats!

```sh
# create a new project
npx sv create my-app
```

To recreate this project with the same configuration:

```sh
# recreate this project
npx sv@1.1.1 create --template minimal --types ts --no-install frontend
```

## Adding features

Add features to your project with `sv add`:

```sh
npx sv add
```

For example, to add Tailwind CSS:

```sh
npx sv add tailwindcss
```

## Developing

Once you've created a project and installed dependencies with `npm install` (or `pnpm install` or `yarn`), start a development server:

```sh
npm run dev

# or start the server and open the app in a new browser tab
npm run dev -- --open
```

## Building

To create a production version of your app:

```sh
npm run build
```

You can preview the production build with `npm run preview`.

The app builds for Cloudflare Pages with `@sveltejs/adapter-cloudflare`. The output goes to `.svelte-kit/cloudflare`; see "Deploy to Cloudflare Pages" below.

## Interview room (AMI-12/13)

`/interviews/<id>/room` runs the live interview: microphone and interviewer audio over WebRTC
(`src/lib/rtc.ts`), signaling and events over the WebSocket (`src/lib/ws.ts`), view state in the
pure reducer `src/lib/room.ts`. The page shows the interviewer state (listening / thinking /
speaking), "Interviewer will say", the question counter, the inactivity countdown, and a Debug
panel with the event log, the per-second `[audio] received user audio` / `sending user audio`
lines and the backend's log-file path.

To try it against the backend's dev socket (no auth, sample bank), set in `frontend/.env`:

```
PUBLIC_WS_URL=ws://localhost:8000/ws/dev
```

then `make dev-room` in one terminal, `npm run dev` here, and open
`http://localhost:5173/interviews/any-id/room`. With `/ws/call` (AMI-11) the room sends the
Supabase session token as the first frame and the id in the URL must be a real interview.

## Pages

- `/login`: Supabase email/password sign-in and sign-up; honours `?next=`. "Forgot password?" opens `/forgot-password` with the typed email.
- `/forgot-password`, `/reset-password`: password reset (AMI-47); see below.
- `/banks`, `/rubrics`: upload a JSON file (validated client-side with the backend's rules), list, delete.
- `/interviews/new`: pick a bank and rubric, edit criterion names, descriptions and weights (sent as a diff), start → room.
- `/interviews/[id]/report`: overall score, one bar per criterion, question cards, delivery metrics, improvements; polls while grading; partial view for cancelled or aborted interviews.

## Forgot password (AMI-47)

`/forgot-password` asks Supabase for a reset email:

- It calls `resetPasswordForEmail` with `redirectTo` set to `<origin>/reset-password`.
- It always shows the same confirmation, whether or not the account exists.
- Resend unlocks after 60 seconds.
- Supabase's email rate limit gets a plain "Too many emails…" message.

`/reset-password` is where the email's link lands:

- It turns the link into a recovery session. It handles each form the link can take:
  - the implicit `#access_token=…`, which is what this project's client uses;
  - a PKCE `?code=`;
  - a `?token_hash=` from a custom email template.
- It removes the link from the address bar.
- It then lets the user choose a new password and sends them on to `/interviews`, signed in.
- An expired or used link offers a new one.

### One-time setup in Supabase (owner)

1. In **Authentication → URL Configuration → Redirect URLs**, add
   `http://localhost:5173/reset-password`, and later the production URL (`https://<your-domain>/reset-password`).
   Supabase only redirects to listed URLs. Without the entry, the email's link lands on the **Site URL** instead and the reset page never opens.
2. Optional: under **Authentication → Emails**, set up custom SMTP. The built-in email service only allows a few emails an hour for the whole project, which is why "email rate limit exceeded" appears.
3. Optional: if you edit the **Reset password** email template, keep `{{ .ConfirmationURL }}`, or use `{{ .RedirectTo }}?token_hash={{ .TokenHash }}&type=recovery`. The page handles both.

Tests never send real emails: the unit tests mock the Supabase client, and `tests/layout/account-layout.pw.ts` mocks Supabase's endpoints in the browser.

## Deploy to Cloudflare Pages (AMI-54)

The frontend is served at `https://<project>.pages.dev` from Cloudflare Pages, built from GitHub on every push. The backend runs at `https://<name>.duckdns.org` (AMI-53, `deploy/README.md`). Agents never deploy; the owner sets this up once.

**Same-origin edge proxy (AMI-55, BUGS.md #20):**

- The browser only talks to the Pages origin. It calls `/api/*` and opens `wss://<project>.pages.dev/ws/call`.
- The Pages worker (`src/hooks.server.ts`) forwards both to `BACKEND_ORIGIN`, server-to-server, WebSocket upgrades included.
- Real browsers couldn't open the backend's own `wss://` address directly.
- WebRTC media still goes straight to the VM over UDP.

### 1. Connect the repository

In the Cloudflare dashboard, go to **Workers & Pages → Create → Pages → Connect to Git**, pick this GitHub repository, and set:

| Setting                   | Value                                                  |
| ------------------------- | ------------------------------------------------------ |
| Project name              | `<project>`, which gives `https://<project>.pages.dev` |
| Production branch         | `main`                                                 |
| Framework preset          | `SvelteKit`                                            |
| Build command             | `npm run build`                                        |
| Build output directory    | `.svelte-kit/cloudflare`                               |
| Root directory (Advanced) | `frontend`                                             |

Notes:

- The output directory is relative to the root directory.
- No compatibility flags are needed. The built worker runs without `nodejs_compat`, as checked locally with `wrangler pages dev .svelte-kit/cloudflare`.

### 2. Environment variables

Under **Settings → Variables and Secrets**, add these to both **Production** and **Preview**:

- The `PUBLIC_*` values and `NODE_VERSION` are build-time values. The `PUBLIC_*` ones are inlined into the bundle and are public.
- `BACKEND_ORIGIN` is read by the worker at runtime and never reaches the browser.
- Never add a secret here: the frontend has none.

| Variable                   | Value                                                          |
| -------------------------- | -------------------------------------------------------------- |
| `NODE_VERSION`             | `22`                                                           |
| `PUBLIC_SUPABASE_URL`      | `https://<project-ref>.supabase.co`                            |
| `PUBLIC_SUPABASE_ANON_KEY` | the project's anon (publishable) key                           |
| `BACKEND_ORIGIN`           | `https://<name>.duckdns.org`, with no path or trailing `/`     |
| `PUBLIC_API_URL`           | empty, or delete it (same origin: `/api`)                      |
| `PUBLIC_WS_URL`            | empty, or delete it (same origin: `wss://<page host>/ws/call`) |

- **Without `BACKEND_ORIGIN`,** `/api` and `/ws/call` answer 503, and the worker logs `[edge] BACKEND_ORIGIN is not set`.
- **If `PUBLIC_API_URL` or `PUBLIC_WS_URL` is set,** the Pages build stops with the reason unless it is a public `https://` or `wss://` address. An https page can't call http or ws, because browsers block that as mixed content. Pages sets `CF_PAGES=1` during its builds, which turns this check on.
- **Local development** keeps the localhost addresses in `frontend/.env`.
- **Cloudflare closes a WebSocket after about 100 s with no traffic.** While the call socket is open, the room sends `{"event":"ping"}` every 25 s.
- **A socket that never opens** (it closes first, or doesn't open within 15 s) shows "Couldn't connect to the interview server", and the debug log keeps the close code.

### 3. Supabase (Authentication)

- **URL Configuration:**
  - **Site URL:** `https://<project>.pages.dev`
  - **Redirect URLs** (keep any you already have):
    - `https://<project>.pages.dev/auth/confirmed`, for email confirmation
    - `https://<project>.pages.dev/reset-password`, for password reset and invitations
    - `https://*.<project>.pages.dev/**`, for preview deployments (optional)
    - `http://localhost:5173/**`, for local development
- **Invite-only sign-up:**
  - Under **Sign In / Providers**, turn **Allow new users to sign up** off. Create account then says "Sign-up is by invitation for now."
  - To invite someone, go to **Users → Add user → Send invitation**.
- **The invitation link:** the invited person lands on "Set your password" (`/reset-password`), sets a password, and continues to Complete your profile.
  - The default **Invite user** email template works: its link lands on the Site URL, and the app forwards it.
  - For links that also work when opened in another browser, change the template's link to `{{ .SiteURL }}/reset-password?token_hash={{ .TokenHash }}&type=invite`.

### 4. Backend

Calls are same-origin through the edge proxy, so CORS no longer applies to the deployed site. The backend's `CORS_ORIGINS` keeps `https://<project>.pages.dev`, which does no harm. The room fetches its ICE servers from the backend's `GET /api/rtc/config`. If that fails, it uses Google STUN in production, or no ICE servers when the backend is on localhost; the room's debug log says which.

### Later: a custom domain

Add it under **Custom domains** in the Pages project. Then update Supabase's Site URL and Redirect URLs, and the backend's `CORS_ORIGINS`, to the new address.

### Checking a build locally (no deploy)

```sh
PUBLIC_API_URL= PUBLIC_WS_URL= npm run build   # same-origin endpoints, as on Pages
npx wrangler pages dev .svelte-kit/cloudflare --binding BACKEND_ORIGIN=http://127.0.0.1:8000
# the built site at http://localhost:8788; /api and /ws/call go through the proxy to a local backend
```

`CF_PAGES=1 npm run build` runs the same endpoint checks as a Pages build.

## Client log (AMI-56)

Every page keeps a verbose client log (`src/lib/clientlog.ts`). Its lines are timestamped `[area]` lines, mirrored to the console:

- **`[page]`:** user agent, platform, screen, language, online/offline, uncaught errors.
- **`[auth]`:** session events, token present or missing and its expiry.
- **`[api]`:** method, path, status, ms, `detail`.
- **`[ws]`:** host, open, every close with code/reason/duration, frames by event name, pings, the connect timeout.
- **`[rtc]`:** ICE hosts, candidate types, state changes, the selected pair, DTLS, audio bytes every 10 s.
- **`[media]`:** getUserMedia and its errors, devices, AudioContext.
- **`[room]`:** phases, the line shown, the user's actions.

Sending:

- Lines are sent to `POST /api/client-logs` every 10 s, and early on a warning or error.
- When the page is hidden or closed, they go by `navigator.sendBeacon`, falling back to a keepalive `fetch`.
- In the room they carry the `session_id`, so the backend files them beside the interview's own log as `LOG_DIR/interviews/<stem>.client.log`. Anything else goes to `LOG_DIR/client/<date>_<user|anon>.log`.

Limits and safety:

- The buffer is capped at 2,000 lines and 256 KB.
- A 429 waits for `Retry-After`, a network error backs off, and a 413 or 422 drops the batch.
- Tokens, passwords, emails and SDP are redacted before anything is sent, and again on the server.
- The room's `?debug=1` panel shows the same lines.
