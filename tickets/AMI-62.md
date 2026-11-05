Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md
Owner: Backend
Pattern to follow: AMI-46 (`docs/content/residency-starters.md`, `backend/supabase/migrations/0006_residency_starters.sql`, `backend/tests/test_residency_starters.py`)

# AMI-62: IMG residency content from the owner's question bank sheet (8 pts)

## Why

On 2026-11-05 the owner asked to integrate a Google Sheet, "Copy of Residency Interview Practice Question Bank", into the residency interviews for IMGs. The sheet is a crowd-sourced list of questions applicants report being asked.

## The source

A snapshot, downloaded 2026-11-05: `/tmp/claude-1000/-home-reaper-OSS-ai-mock-interview/5d4c5584-52c7-4a6f-a2f6-7618ea08fdd2/scratchpad/imgsheet/sheet.csv`. It's one tab with 491 rows.

| Column | Content | Use |
|---|---|---|
| E (index 4) | "All reported interview questions", about 490 | **Use** |
| B (index 1) | "Standard Interview Questions You Should Expect", 18 numbered lines plus a few tips | **Use** the questions, not the tips |
| G and H (6, 7) | "Ideas for Questions for Interviewers", 113 items with "Who" (PD, Residents, Faculty) | **Out of scope.** Report the count; the owner decides later |

- Don't commit the raw CSV. It's someone else's compilation.
- Use the questions only. Write every key point yourself. Copy no answer text from anywhere.

## What to build

1. **Curate: `docs/content/img-question-bank.md`.**
   - Normalise each question's wording: fix typos, keep one question per item, and split compound items only where they're two separate questions.
   - Drop duplicates, near-duplicates, non-questions, and anything already among the 44 residency or 4 general starters.
   - **Exclude, listing each with its reason:**
     - questions programs are not allowed to ask: marital status, children or pregnancy, religion, age, national origin;
     - questions that ask how you will rank the program (NRMP rules);
     - pure medical-knowledge quiz items.
   - Each kept question gets:
     - tags: always `residency` and `img`, plus one or two theme tags from a short fixed list you define in the doc (for example motivation, career-goals, path-and-gaps, us-experience, visa, behavioural, conflict, feedback, stress, strengths-weaknesses, patient-story, communication, teamwork, leadership, ethics, research-cv, personal, plus specialty tags where a question is specialty-specific);
     - exactly 3 private key points: what a strong answer covers, in the style of 0006, generic and never program-specific.
   - The doc also carries:
     - counts: source rows, kept, merged as duplicates, excluded by reason;
     - a source note: an owner-provided copy of a crowd-sourced bank, 2026-11-05, questions used and key points original.
2. **New IMG interviews.** Six themed interviews of **6 questions each**, drawn from the curated bank, with the "Residency interview" rubric:
   - the persona is the existing IMG interview's community-program director, or a close variant;
   - the titles start "IMG residency: …";
   - suggested themes, to adjust if the data suggests better ones: motivation and fit; your path (gaps, year of graduation, US clinical experience, visa); behavioural; patients and teams; ethics and professionalism; the program director's rapid round (strengths and weaknesses, red flags, CV and research, "anything else").
   
   The existing interview 4, "Residency for international medical graduates", stays unchanged.
3. **The library.** Every kept question, including those not in the six interviews, becomes a starter question (`owner_id` null). That makes it visible on the Questions page, available to Practise next, and usable in the builder.
4. **Migration `0007_img_question_bank.sql`.** Follow 0006's pattern:
   - one jsonb document matching the content doc exactly;
   - idempotent: lookups by title and text, `on conflict do nothing`, and a second run inserts nothing;
   - a final consistency check that rolls back on mismatch;
   - `created_at` ordering so the general starter stays first and the 0006 starters keep their order;
   - it respects every existing constraint: question length 1–500, the key-point and tag checks (`private.tags_ok`), and 1–15 questions per interview.
   
   Check it with `scripts/check_migrations.sh` (applied twice). **The Manager applies it** through the Supabase connector after review.
5. **Tests**, following `test_residency_starters.py`:
   - the doc and the migration agree;
   - the counts;
   - unique texts;
   - exactly 3 key points each;
   - valid tags;
   - every question carries `residency` and `img`;
   - interview sizes and order;
   - no overlap with the existing starters;
   - none of the excluded categories slipped in.
6. **Check the effect on the app.** About 300 more starter questions will show on the Questions page and feed Practise next. Confirm `GET /questions` and Practise next stay fast with that many: time them in a test with a fake DB of that size. If the Questions page needs paging or a default filter, say so; the Frontend change would be its own ticket.

## Rules

- No Gemini or Live calls: the key points are written by you, not by a model call. No credentials, no commits.
- `make test`, ruff, mypy and check_secrets are clean.
- One `DECISIONS.md` line per choice: the exclusion policy, the theme tags, the interview split, and keeping interview 4 unchanged.

## Report back with

- the counts;
- the six interviews with their questions;
- the exclusion list summary;
- a sample of 10 questions with their key points;
- the timings from item 6.
