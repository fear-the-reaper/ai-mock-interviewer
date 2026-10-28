Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md
Design (authoritative): docs/wave10-product.md §5

# AMI-41: Analysis: interview summary and progression across attempts (5 pts)

## Summary

Owner request after the first manual pass (2026-10-24). Backend: analyze-v3 with interview_summary and progress, previous attempts in the input, deltas computed in code, stored on the report, GET /interviews/{id}/progress. Frontend: summary at the top of the report, progress section with a chart (dataviz skill) and deltas, attempts list on the interview page.

## Acceptance Criteria

- [ ] Everything in docs/wave10-product.md §5 for this ticket, with tests
- [ ] No Gemini or Gemini Live calls by agents (CLAUDE.md rule 8); Supabase calls allowed
- [ ] `make test`, ruff, mypy, `npm run check`, `npm run lint`, secrets check clean
- [ ] DECISIONS.md line per choice; deviations from the design reported to the Manager
