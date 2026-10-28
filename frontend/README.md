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

> To deploy your app, you may need to install an [adapter](https://svelte.dev/docs/kit/adapters) for your target environment.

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
