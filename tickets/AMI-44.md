Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md
Related: AMI-41 (progress across attempts), AMI-43 (analyze-v4)

# AMI-44: Analysis sees all previous interviews and keeps a track of improvement areas (5 pts)

## Summary

Owner request, 2026-10-26: "make sure the final analysis sees previous interviews' results, take them as well with this one, and make a proper track of it."

In the owner's manual interview `754f8470…`, the brain log says `progress previous_attempts=0`. Two causes:

1. The owner's earlier completed General interview, `e8ec33ff…` (24 Oct, score 2.60, analyze-v1), has `sessions.interview_id = NULL`. It was made before interviews were templates. The previous-attempts loader matches on `interview_id`, so it never finds that session.
2. AMI-41 only ever looks at earlier attempts of the same interview. The owner wants every previous interview taken into account, plus a proper track across sessions.

## Acceptance Criteria

- [ ] **Link legacy sessions.**
  - Write a migration file that sets `interview_id` on legacy sessions whose `interview_id` is NULL, matching the snapshot title to the starter interview of that title (for this owner, "General interview" → interview 1).
  - Report what it would change before I apply it.
  - The loader also tolerates legacy reports: analyze-v1 shape, and criterion ids that differ from the current rubric.
- [ ] **All previous interviews in the analysis input.** Keep the same-interview attempts (last 3) for deltas, exactly as now. Add the user's other recent completed sessions:
  - last 5 across all interviews, newest first;
  - for each: date, interview title, overall score, criterion names with averages, and the improvements suggested then.
  - Use them to name recurring patterns, such as "this came up in your Backend interview too".
- [ ] **A proper track of improvement areas.**
  - Give each improvement in a stored report a stable id.
  - analyze-v5 receives the previous improvements with their ids, and for each new improvement returns `continues` (a previous improvement's id, or null).
  - The backend builds threads from this. Each thread holds the area, the sessions it appeared in, the first and last time it was seen, and its current status: open, improving or resolved. A previous improvement that is not continued, and was judged addressed, counts as resolved.
  - `status` on each improvement (new | repeated | improving) now considers every previous session, not just the same interview.
- [ ] **`GET /me/progress`**, computed at read time, for the Analysis page:
  - a timeline of completed sessions: date, interview, overall score, criteria;
  - the improvement threads, open ones first.
  - Pin the shape in IMPLEMENTATION_PLAN.md "Shared Contracts".
- [ ] The analysis log line shows how many same-interview and other-interview sessions it used, and the threads it continued.
- [ ] Tests (fake LM):
  - legacy linking and legacy report loading;
  - cross-interview input, capped and ordered;
  - thread building: continue, resolve, new;
  - the endpoint;
  - v3 and v4 reports still loading.
- [ ] No Gemini or Live calls by agents (rule 8). Give the owner the command to check one real analysis with previous sessions.
- [ ] `make test`, ruff, mypy and the secrets check are clean. One DECISIONS.md line per choice.
