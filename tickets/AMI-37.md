Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md
Design (authoritative): docs/wave10-product.md §2

# AMI-37: Data model v3: questions, interviews, sessions (8 pts)

## Summary

Owner request after the first manual pass (2026-10-24). Backend: migration 0003_interview_builder.sql (new tables, renames, bank-to-question data migration, RLS, indexes), db.py, the full API in §2, Brain built from a session's interview snapshot, WebSocket auth with session_id. The Manager reviews and applies the migration; agents do not apply it.

## Acceptance Criteria

- [ ] Everything in docs/wave10-product.md §2 for this ticket, with tests
- [ ] No Gemini or Gemini Live calls by agents (CLAUDE.md rule 8); Supabase calls allowed
- [ ] `make test`, ruff, mypy, `npm run check`, `npm run lint`, secrets check clean
- [ ] DECISIONS.md line per choice; deviations from the design reported to the Manager
