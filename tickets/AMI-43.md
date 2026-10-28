Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md
Design (authoritative): docs/design/redesign.md (Report, Questions) + docs/design/prototype/Report.dc.html

# AMI-43: Report data for the redesigned report page (5 pts)

## Summary

The approved report page needs some data the backend does not produce yet. This ticket adds it: `analyze-v4`, plus fields the backend computes itself. The analysis model returns text only. The backend does all arithmetic (CLAUDE.md rule 4).

Already available, no change needed:
- `strengths`, `say_more`, `avoid_saying`;
- per question: `asked_text`, `followups`, the grade (criteria with `reason`, `covered_points`, `missed_points`, `should_have_said`, `avoid_saying`) and `metrics`;
- `progress`, `deltas`, `interview_summary`.

## Acceptance Criteria

- [ ] **analyze-v4** adds the following. Keep v3's fields; the prompt version is logged and stored.
  - **Per improvement:**
    - `why`: one sentence on why it matters;
    - `quote`: a short verbatim phrase from the candidate. It is dropped if not found in the transcripts, as with grade evidence;
    - `steps`: 1 to 3 concrete actions;
    - `stronger_version`: 1 to 3 sentences, written from the candidate's own material;
    - `status`: `new` | `repeated` | `improving`, judged against the previous attempt's improvements. It is `new` when there is no previous attempt.
  - Keep `text`, `how_to_fix` and `question_ids` on each improvement for older readers.
  - **`criterion_notes`:** `{criterion_id: one sentence}`, how the candidate did on that criterion across the interview.
  - **`question_notes`:** `{question_id: one sentence}`, the one-line verdict shown on each question row.
- [ ] **`delivery_summary` on the report, computed in code from the per-question metrics.** Each field is a value plus a band (`good` | `watch`), with thresholds as constants in one place:
  - `words_per_minute`: average, good 130–160;
  - `fillers_per_100_words`: good under 3;
  - `average_answer_seconds`: good 45–90;
  - `time_to_first_word_s`: average, good up to 3;
  - `followups_needed`: count and question count.
- [ ] **`practise_next` on `GET /sessions/{id}/report`, computed in code at read time.**
  - Up to 3 library questions (the user's own plus starters) not asked in this session.
  - Ranked by tag overlap with the questions linked to the improvements, then by the lowest-scoring questions' tags.
  - Each entry: `question_id`, `text`, `tags`, and `targets`, the index of the improvement it addresses, or null.
- [ ] **`GET /questions` returns `used_in`** (the number of the user's interviews containing the question) for the Questions page.
- [ ] **Interviews:** `GET /interviews` keeps `attempts` and `best_score` (or adds them if missing) for the Interviews table.
- [ ] Pydantic models, a fake-LM fixture for v4, and tests for:
  - quote filtering;
  - the delivery bands;
  - practise_next ranking and exclusions;
  - `used_in`;
  - v3 reports still loading.
- [ ] No Gemini or Gemini Live calls by agents (CLAUDE.md rule 8). Hand the owner the exact command to check one real analysis.
- [ ] Every DB change is a migration file. The Manager applies it through the Supabase connector.
- [ ] `make test`, ruff, mypy and the secrets check are clean.
- [ ] Pin the response shapes in IMPLEMENTATION_PLAN.md "Shared Contracts" for the Frontend.
- [ ] One DECISIONS.md line per choice.
