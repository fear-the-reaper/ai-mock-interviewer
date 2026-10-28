Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md

# AMI-32: Mandatory candidate name (backend, dev room, app) (3 pts)

## Summary

Owner, 2026-10-24: "the name should be mandatory". Backend: `POST /api/interviews` returns 422 `{"detail":"name_required"}` when the verified token has no `user_metadata.full_name`; `/ws/call` closes 4422 ("name required") before starting when the token has no name; `/ws/dev` refuses `offer` until a non-empty `hello.name` arrived (close 4422). The intro check never asks for the name (remove that branch; the profile name is always `name_source: account`). Dev room: Start disabled until the name field is filled (trimmed, 1–60 chars). App: sign-up already requires it; `/interviews/new` blocks Start until `full_name` exists (already); the room shows a clear message on close 4422. Tests both sides; e2e: a user without a name cannot start (API 422 and UI prompt).

## Acceptance Criteria

- [ ] Behaviour above implemented on every side it names, with tests
- [ ] No real model calls by agents (owner rule); fake LM and fake bridges only
- [ ] `make test`, ruff, mypy, `npm run check`, `npm run lint`, secrets check clean
- [ ] DECISIONS.md line for each choice
