Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md
Owners: Backend (limit), Frontend (requests)

# AMI-63: Show the whole question library (2 pts)

## Why

Migration 0007 (AMI-62) is applied in production, so there are now 245 starter questions plus each user's own. `GET /api/questions` caps `limit` at `MAX_LIMIT`, and the Questions page and the builder's question picker ask for 200 (newest first). So the oldest starters, most of the IMG bank, don't appear on either.

## Contract

`GET /api/questions` accepts `limit` up to **1000**, through a new `QUESTIONS_MAX_LIMIT` that only this endpoint uses. The default and every other endpoint are unchanged.

Paging with `before=` stays as it is. Its cursor is `created_at` alone, which can skip rows that share a timestamp, so nothing should rely on it for the full library. Record that as a known limit in `DECISIONS.md`.

## Acceptance Criteria

- [ ] **Backend:**
  - the new limit;
  - a test that 1000 is accepted, 1001 is rejected with 422, and 245 starters plus a user's own all come back in one call;
  - the timing for a 1000-row response with the fake DB, in the report;
  - Shared Contracts updated.
- [ ] **Frontend:**
  - the Questions page and the builder's question picker request `limit=1000`;
  - tag pills and search still work over the full list;
  - a test that the page shows a question beyond the 200th;
  - it stays usable at about 250 rows on desktop and phone, without paging.
- [ ] No Gemini calls, no credentials, no commits. The gates are clean on both sides.
- [ ] **Deploy together:** frontend and backend. The Manager does it with the owner's go-ahead.
