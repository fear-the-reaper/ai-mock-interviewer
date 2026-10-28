Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md
Content (approved by the owner 2026-10-27): docs/content/residency-starters.md

# AMI-46: Residency starter interviews (3 pts)

## Summary

Seed the owner-approved US residency starters as shared starters (`owner_id is null`), in the same shape as "General interview":
- one rubric, "Residency interview";
- 44 questions, each with tags and 3 key points;
- 8 interviews, each with a persona, tags, the rubric and ordered questions.

## Acceptance Criteria

- [ ] **Migration `backend/supabase/migrations/0006_residency_starters.sql`.** It inserts everything in docs/content/residency-starters.md exactly as written:
  - In each question's key-points cell, split the points on " · ".
  - Rubric `data` is `{title, criteria:[{id, name, weight, description}]}`, like the General rubric.
  - Interview tags come from the doc's "Tags" line. The question order is the table order.
- [ ] **Idempotent, with no hardcoded generated ids.** Use CTEs and look rows up by title or question text. Running it twice inserts nothing new.
- [ ] `check_migrations.sh` passes, with 0006 applied twice.
- [ ] **Tests:**
  - counts: 1 rubric, 44 questions, 8 interviews, 44 items;
  - every question has 3 key points and the `residency` tag;
  - the starters appear for a new user through GET /interviews and GET /questions, with Starter flags, `used_in` and tags;
  - starting a session on one snapshots the persona and rubric correctly.
- [ ] **Persona names.** Check that the room shows the persona's name ("Dr. Daniel Reyes · speaking") and the right avatar initial, and that the opening line uses the name. If the name is derived from the persona text (the part before the first comma), confirm it works for "Dr. …" names. Report anything that breaks.
- [ ] **Don't apply the migration.** Report exactly what it will insert. The Manager applies it through the Supabase connector after review.
- [ ] No Gemini or Live calls. `make test`, ruff, mypy and the secrets check are clean. One DECISIONS.md line.
