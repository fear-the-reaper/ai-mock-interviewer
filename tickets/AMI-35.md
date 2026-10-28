Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md

# AMI-35: Interview history on the home page (2 pts)

## Summary

Signed-in home page lists the user's interviews from `GET /api/interviews` (date, bank title, status, overall score when COMPLETE), newest first, with links to the report (COMPLETE/CANCELLED/ABORTED) and a "Start a new interview" button; paginated with the API's `limit`/`before`. If `GET /api/interviews` lacks the overall score, the Backend agent adds `overall_score` (null unless a report exists) to each row. Empty state links to /interviews/new. Signed-out home stays the landing page. Vitest for the list states.

## Acceptance Criteria

- [ ] Behaviour above implemented on every side it names, with tests
- [ ] No real model calls by agents (owner rule); fake LM and fake bridges only
- [ ] `make test`, ruff, mypy, `npm run check`, `npm run lint`, secrets check clean
- [ ] DECISIONS.md line for each choice
