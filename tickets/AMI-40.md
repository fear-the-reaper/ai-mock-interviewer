Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md
Design (authoritative): docs/wave10-product.md §4

# AMI-40: Interview room: Google Meet / micro1 layout and Done answering (5 pts)

## Summary

Owner request after the first manual pass (2026-10-24). Frontend: pre-join screen, top bar with stage and timer, animated interviewer orb by state, caption with the current line, Recording pill, Done answering button, local self-view camera tile, bottom control bar (mic, camera, captions, Leave), Preparing-your-feedback state, debug behind ?debug=1. Backend: done_answering event → Live audio_stream_end, logged and counted.

## Acceptance Criteria

- [ ] Everything in docs/wave10-product.md §4 for this ticket, with tests
- [ ] No Gemini or Gemini Live calls by agents (CLAUDE.md rule 8); Supabase calls allowed
- [ ] `make test`, ruff, mypy, `npm run check`, `npm run lint`, secrets check clean
- [ ] DECISIONS.md line per choice; deviations from the design reported to the Manager
