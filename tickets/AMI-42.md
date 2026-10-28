Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md
Design (authoritative): docs/design/redesign.md + docs/design/prototype/

# AMI-42: Frontend redesign to the approved prototype (8 pts)

## Summary

The owner approved the prototype on 2026-10-25. Rebuild every screen to match it:
- the app shell with the sidebar: Interviews, Questions, Rubrics, Analysis;
- the Interviews, Questions, Rubrics, Edit interview and Report pages;
- the Before you start screen;
- the interview room in the "question first" layout, desktop and phone.

This replaces the green "across the table" design and the Meet/micro1 room.

## Acceptance Criteria

- [ ] Each page matches its prototype board in layout, sizes, colours, type and behaviour, in light and dark. The room is always dark.
- [ ] Tags are round pills everywhere:
  - on Interviews and Questions, clicking one filters that page;
  - a `?tag=` query parameter selects the same filter, so the Editor's tag links open the Questions page already filtered.
- [ ] Numbers in tables are centred under their headers, in tabular figures in Geist. Geist Mono is not used.
- [ ] Room:
  - The current question is shown large on the left. It is the latest `say` line of kind question, follow_up or clarify.
  - A follow-up replaces the question with the 170ms fade-swap; it never appears as a sub-label.
  - The label reads "Maya · state". The voice bars change continuously across speaking, listening and thinking.
  - The listening hint's space is always reserved, so nothing shifts.
  - There is no question progress in the header.
- [ ] Removed:
  - the Done answering button and its client event;
  - the "Recording…" pill;
  - captions and the CC toggle;
  - the Orb;
  - Meet styling.
  - The backend `done_answering` handler stays; no client sends it.
- [ ] Before you start: device rows with a live mic meter, a test sound, a camera preview in the self-view position, Start interview and Back. Nothing connects until Start.
- [ ] Report: all eight sections in the prototype's order.
  - Sections whose data comes from AMI-43 render from the new fields when present. When absent (reports made with analyze-v3), they degrade cleanly: hide the missing parts, never show empty headings.
- [ ] Rubrics:
  - list and editor;
  - weights with − and + and a live "Share of score";
  - the "How the score is worked out" example;
  - starter rubrics read-only with Duplicate to edit.
- [ ] Questions:
  - "In N interviews", from AMI-43's usage count; hidden until that field exists;
  - expand a row for key points and actions;
  - inline composer with token tags;
  - Import JSON.
- [ ] Mobile: no horizontal scroll at 390px. The room has no scrolling.
- [ ] Unit tests for the filter logic, the question-line selection in the room (kinds, follow-up replace, nudge ignored) and the report fallbacks. `test:layout` updated.
- [ ] No Gemini or Gemini Live calls by agents (CLAUDE.md rule 8). The owner checks the real room.
- [ ] `npm run check`, `npm run lint` and the secrets check are clean.
- [ ] One DECISIONS.md line per choice; deviations reported to the Manager.

## Notes

- **Owner rules:** see "Owner rules" in docs/design/redesign.md. No gradients, no banned fonts, no card wrappers, no Meet copy.
- **Order:**
  1. shell and tokens;
  2. room and Before you start;
  3. Interviews, Questions, Rubrics, Editor;
  4. Report, with the AMI-43 fields last.
