Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md
Owner: Frontend
Facts source: PRODUCT.md "Data and privacy facts" and "Accounts and data"

# AMI-61: Privacy notice and terms pages (3 pts)

## Why

The owner is inviting beta testers, some in the UK and EU. The app has no privacy notice and no terms. The Sales agent and the Manager agree that nothing goes out until both exist. The owner said "make one" (2026-11-03).

## Who and what (from the owner)

- **Product:** AMI, pronounced "Amy". A product of **Shahmat Industries** (https://shahmat.dev).
- **Contact for privacy and deletion requests:** hello@shahmat.dev
- **Live at** https://ai-mock-interview-3he.pages.dev

## Acceptance Criteria

- [ ] **Two public pages, `/privacy` and `/terms`.**
  - They need no sign-in, are linked from the sign-in, set-password and forgot-password pages and from the app's sidebar or footer, and work at phone width.
  - The style is plain text in the existing type and palette, laid out like Linear's legal pages (`docs/design/redesign.md`). No cards and no new colours.
- [ ] **The privacy notice.** Plain English and short sections. Every fact comes from `PRODUCT.md` or the code; nothing is invented. It covers:
  - **Who we are:** Shahmat Industries, the product AMI, and the contact address.
  - **What we collect:**
    - the account: first and last name, date of birth, country, email;
    - interview sessions: transcripts, scores and reports;
    - the per-interview server log, which includes what you said;
    - the browser's diagnostic log, which contains no transcripts and has tokens, passwords and emails redacted.
  - **What we don't collect:**
    - answer audio, which is processed in memory to run and grade the interview and never saved;
    - camera video, which never leaves your device;
    - analytics or advertising trackers. There are none in the app; Supabase's sign-in session lives in browser storage.
  - **Why:** to run the interview, grade it, show your report and progress, and fix problems.
  - **Who processes it:**
    - Google Cloud: Vertex AI Gemini, which receives answer audio and transcripts, and the server VM in the US;
    - Supabase: the database and sign-in;
    - Cloudflare: website hosting and the connection to the server.
    
    Data is processed in the US.
  - **How long:** data is kept while your account exists. Email us to delete your account and data, and we delete it within 30 days, server interview logs included.
  - **Your rights:** access, correction and deletion, by email. If you are in the UK or EU, you can also complain to your data protection authority.
  - **Age:** 13 or older, matching the sign-up rule.
  - **Changes:** the page shows an "Effective" date, and material changes are announced in the app or by email.
- [ ] **The terms.** Short and plain. They cover:
  - AMI is an AI practice tool. It is not admissions, career, legal or medical advice, and it doesn't guarantee any interview or Match outcome.
  - The interviewer personas are fictional.
  - The beta may change or be unavailable. It runs a limited number of interviews at a time.
  - Acceptable use: one person per account; no abuse, scraping or attempts to break the service; and you only upload content you have the right to use.
  - Your content stays yours. You let us process it to provide the service.
  - We can suspend accounts that break the terms.
  - Liability is limited as far as the law allows.
  - Contact: hello@shahmat.dev
  - **Governing law** is left as a visible `[to be confirmed by the owner]` line. Don't guess a country.
- [ ] **Both pages carry an "Effective 2026-11-03" date.** Each opens with a one-line plain summary.
- [ ] **The set-password page** (an invited user's first step) shows "By continuing you agree to the [Terms] and [Privacy notice]."
- [ ] **No legal advice is implied.** Report a draft notice that says the owner should have a lawyer review it before paid plans start. The note goes in the report, not on the page.
- [ ] **Tests:** both routes render without a session, the links exist on the auth pages, and the set-password agreement line is shown. `npm run check`, `npm run lint` and the tests pass.
- [ ] One `DECISIONS.md` line per choice. No Gemini calls, no credentials, no commits.

## Out of scope

Self-serve account deletion, a cookie banner (no trackers, so none is needed), and automatic log expiry. These can be filed later if the owner wants them.
