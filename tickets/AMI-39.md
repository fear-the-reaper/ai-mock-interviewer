Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md
Design (authoritative): docs/wave10-product.md §2

# AMI-39: Builder: question library, interviews, rubrics in the app (5 pts)

## Summary

Owner request after the first manual pass (2026-10-24). Frontend: /questions (create, edit, delete with in-use warning, tags, search and tag filter, JSON import including old bank files), /interviews (list with attempts; create and edit: title, persona, pick and reorder questions, rubric, tags; start a session), /rubrics editable in a form (not only JSON). Starter items read-only with a Starter badge; 'Duplicate to edit' on starters.

## Acceptance Criteria

- [ ] Everything in docs/wave10-product.md §2 for this ticket, with tests
- [ ] No Gemini or Gemini Live calls by agents (CLAUDE.md rule 8); Supabase calls allowed
- [ ] `make test`, ruff, mypy, `npm run check`, `npm run lint`, secrets check clean
- [ ] DECISIONS.md line per choice; deviations from the design reported to the Manager
