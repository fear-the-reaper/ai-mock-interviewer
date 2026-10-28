Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md

# AMI-47: Forgot password and set a new password (3 pts)

## Summary

Owner request, 2026-10-28: "make forget password functionality". The app has no password reset today. The owner couldn't get back into their account: the dashboard's recovery email signs you in but leaves no way to choose a new password, and Supabase's built-in email service hits "email rate limit exceeded" after a few emails an hour.

## Acceptance Criteria

- [ ] **Sign-in page:** a "Forgot password?" link next to the password field opens `/forgot-password`.
- [ ] **`/forgot-password`:**
  - An email field and "Send reset link". The email is prefilled when coming from sign-in.
  - It calls `supabase.auth.resetPasswordForEmail(email, { redirectTo: <origin>/reset-password })`.
  - It always shows the same neutral confirmation, so it never reveals whether an account exists: "If an account exists for that email, we've sent a link to reset your password. Check your inbox and spam folder."
  - "Resend" unlocks after a 60 s cooldown.
  - **Rate limit:** when Supabase returns its email rate-limit error (HTTP 429 or `over_email_send_rate_limit`), show a plain message: "Too many emails were sent in the last hour. Try again later." Never show the raw error.
- [ ] **`/reset-password`** (where the email link lands):
  - It establishes the recovery session from the link, whichever form the project's flow uses: PKCE `?code=` through `exchangeCodeForSession`, or the token hash, or the `PASSWORD_RECOVERY` auth event. The tokens are then removed from the address bar.
  - Form: new password and confirm, with a show/hide toggle. The minimum length matches the project's Supabase setting, and the messages are clear.
  - It calls `supabase.auth.updateUser({ password })`. On success it says "Password updated" and goes to `/interviews`, signed in.
  - **Expired, invalid or used link:** "This link has expired or was already used." with a button to send a new one, opening `/forgot-password`.
  - The auth guard and the profile gate must not redirect away from `/reset-password` before the recovery session is handled.
- [ ] **Design:** same look as the sign-in page, in the approved Linear style (docs/design/redesign.md tokens), light and dark, with no horizontal scroll at 390 px.
- [ ] **Security:**
  - Never log the URL, code or tokens (CLAUDE.md rules 1 and 5).
  - Generic errors only.
  - No secrets in code; the existing public anon key setup only.
- [ ] **Tests:**
  - unit tests with a mocked Supabase client: send, neutral confirmation, cooldown, rate-limit message, recovery-session paths, mismatch and length validation, the success redirect, the expired-link state, and the guard not redirecting;
  - `npm run check`, `npm run lint`, the unit tests, `test:layout` and the secrets check all green;
  - no real emails sent by agents (each one counts against the project's hourly limit).
- [ ] **Owner setup, documented in frontend/README:** add `http://localhost:5173/reset-password`, and later the production URL, to Supabase **Authentication → URL Configuration → Redirect URLs**.
- [ ] One DECISIONS.md line per choice. Update AMI-47's row.
