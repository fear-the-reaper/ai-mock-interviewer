Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md

# AMI-34: Starter bank and rubric shared with every user (3 pts)

## Summary

A new account has no banks or rubrics, so it cannot start an interview without uploading JSON. Add shared starter content (Manager decision; the document is silent): migration `0002_shared_starters.sql`: rows with `owner_id is null` are shared; RLS adds select-only policies `to authenticated using (owner_id is null)`; insert the general-bank-v2 bank and general-rubric (data copied from backend/samples) idempotently (fixed UUIDs, `on conflict do nothing`). API: list endpoints return own + shared rows with `shared: true|false`; `DELETE` on a shared row → 403; `POST /api/interviews` accepts shared ids. Backend writes the migration file and code only; Migration applied 2026-10-24 by the Manager through the Supabase connector (verified: starter rows and both select policies). App: shared rows show a "Starter" badge, no Delete button; `/interviews/new` preselects the starter bank and rubric when the user has none of their own.

## Acceptance Criteria

- [ ] Behaviour above implemented on every side it names, with tests
- [ ] No real model calls by agents (owner rule); fake LM and fake bridges only
- [ ] `make test`, ruff, mypy, `npm run check`, `npm run lint`, secrets check clean
- [ ] DECISIONS.md line for each choice
