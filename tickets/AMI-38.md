Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md
Design (authoritative): docs/wave10-product.md §3

# AMI-38: Interviewer persona in every prompt (3 pts)

## Summary

Owner request after the first manual pass (2026-10-24). Backend: the persona as the base system prompt layer for voice-v3, check-v4, flow-v5, opening-v1 and analyze-v3 (grading excluded), the process instructions layered after it with precedence; intro stage removed (opening introduction then question 1); question tags passed to Check, Flow and grading; docs/interview-stages.md updated.

## Acceptance Criteria

- [ ] Everything in docs/wave10-product.md §3 for this ticket, with tests
- [ ] No Gemini or Gemini Live calls by agents (CLAUDE.md rule 8); Supabase calls allowed
- [ ] `make test`, ruff, mypy, `npm run check`, `npm run lint`, secrets check clean
- [ ] DECISIONS.md line per choice; deviations from the design reported to the Manager
