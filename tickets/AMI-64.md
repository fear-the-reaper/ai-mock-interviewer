Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md
Owners: Backend (content, migration 0008, endpoint), then Frontend (display)
Source: the AMI-62 sheet snapshot, `/tmp/claude-1000/-home-reaper-OSS-ai-mock-interview/5d4c5584-52c7-4a6f-a2f6-7618ea08fdd2/scratchpad/imgsheet/sheet.csv`, columns G and H

# AMI-64: Interview types (PD, resident, faculty, chair) and "questions to ask" (5 pts)

## Why

The owner (2026-11-05): the sheet's "Who" column is "for which interview, i.e. PD, residency, faculty, etc." A residency interview day has separate interviews with the program director, residents, faculty and sometimes the chair. The owner wants the question bank and the interviews organised by that type.

## Tags

There are four interview-type tags, lowercase, valid under `private.tags_ok`:

| Tag | Interview with | Sheet "Who" value |
|---|---|---|
| `pd-interview` | the program director or an associate PD | PD |
| `resident-interview` | residents, including the pre-interview social | Residents |
| `faculty-interview` | faculty and attendings, including scenario stations | Faculty |
| `chair-interview` | the department chair | Chair |

## What to build (Backend)

1. **Tag the residency starter questions:** all 44 from 0006 and all 197 from 0007, each with one or more interview-type tags for the interviews it is typically asked in. This is **our classification**: the sheet has no "who" for interview questions.
   - Write the rule in the content docs, for example:
     - PD: fit, path, scores and red flags, career plans;
     - residents: personal, teamwork, life outside medicine, curveballs, "why here";
     - faculty: clinical stories, ethics scenarios, teaching, research;
     - chair: vision, leadership, health policy, career goals.
   - Add the tags; change no text or key points.
2. **Tag the residency starter interviews** (the 8 from 0006 and the 6 from 0007) by their persona's role. For example, all six AMI-62 interviews have a PD persona, so `pd-interview`; 0006's ethics stations are faculty, so `faculty-interview`. Record each choice in the doc.
3. **Three new IMG interviews**, 6 questions each from the bank by tag, on the "Residency interview" rubric:
   - **"IMG residency: resident interview":** a PGY-2 resident who trained abroad; relaxed and conversational; fit, teamwork, life outside medicine, "why here".
   - **"IMG residency: faculty interview":** an attending; clinical stories, teaching, ethics, how they learn.
   - **"IMG residency: chair interview":** the department chair at an academically affiliated program; vision, leadership, career goals, health policy.
   
   PD interviews already exist: the six from AMI-62.
4. **"Questions to ask"**, the sheet's column G with "Who" from column H (112 items).
   - Normalise and de-duplicate them as in AMI-62, and fix typos such as "e..".
   - Exclude anything asking how the program will rank the applicant (NRMP rules), and list the exclusions.
   - Store them as a **separate read-only starter list**, not as interview questions, because the candidate asks these: a new table `public.ask_questions (id, text, who text[], created_at)`.
     - RLS: any signed-in user can select; there are no client writes.
     - `who` uses the four tags above.
   - Add a content doc section.
5. **An endpoint, `GET /api/ask-questions?who=<tag>`:** signed in; returns `[{id, text, who}]`; `who` is optional (no filter returns all); an unknown tag gives 422. Pin it in Shared Contracts.
6. **Migration `0008_interview_types.sql`.**
   - It does three things:
     - adds the tags to existing starters (in an idempotent way);
     - inserts the three interviews;
     - creates `ask_questions`, with its RLS and seed data.
   - It ends with a final consistency check, and the same pattern as 0006 and 0007.
   - Check it with `check_migrations.sh` (applied twice). The Manager applies it after review.
7. **Tests:**
   - every residency starter question and interview has at least one interview-type tag;
   - the new interviews' sizes and order;
   - the `ask_questions` count, its `who` values, and no ranking questions;
   - the endpoint's filter and its 422.
   - The general interview and its 4 questions get no interview-type tags.

## Then (Frontend, after Backend reports the contract)

- **The interview page before starting, and the report:** for an interview with an interview-type tag, show a collapsible "Questions you could ask the {program director | residents | faculty | chair}" list from `/api/ask-questions?who=…`, in plain text in the existing style.
- **The Questions page and the Interviews page:** the four tags show as pills and filter like any other tag. Check how they read; a friendlier label such as "PD interview" for `pd-interview` is acceptable if it's done in one place.

## Rules

- No Gemini calls, no credentials, no commits; gates clean.
- One `DECISIONS.md` line per choice: the tag names, the classification rule, the separate table, and the ranking exclusion.
- The migration and the deploy wait for the Manager's review and the owner's go-ahead.

## Scope change (owner, 2026-11-05): the "IMG Residency Template"

The owner wants an **"IMG Residency Template"** that holds all four interview types, so a candidate can practise a whole IMG interview day. This **replaces item 3** above: don't build three standalone interviews. Build these four instead.

| Order | Title | Interview type tag | Persona: one fictional community program that trains many IMGs |
|---|---|---|---|
| 1 | IMG Residency Template: PD interview | `pd-interview` | Dr. Anita Kapoor, program director (the AMI-62 persona) |
| 2 | IMG Residency Template: resident interview | `resident-interview` | a PGY-2 resident at the same program who also trained abroad; relaxed and conversational |
| 3 | IMG Residency Template: faculty interview | `faculty-interview` | an attending at the same program; clinical stories, teaching, ethics |
| 4 | IMG Residency Template: chair interview | `chair-interview` | the department chair; vision, leadership, career goals, health policy |

- **Content:** 6 questions each from the residency bank, chosen by interview-type tag. The PD interview covers the essentials: your journey, why this specialty, why this program, red flags or gaps, Step 3 and visa, your questions for us. It can overlap with the AMI-62 PD interviews.
- **Tags:** every one is tagged `residency`, `img`, `img-residency-template` and its interview type. All four use the "Residency interview" rubric.
- **Order:** set `created_at` so the four sort together in the order above.
- **Unchanged:** items 1, 2 and 4–7 still apply (type tags on every residency question and interview, the questions-to-ask list, the endpoint, migration 0008, tests). The tests also check that the template has exactly these four, in order, one of each type.
- **Frontend:**
  - The Interviews page shows the template as **one group at the top**, headed "IMG Residency Template" with a one-line description ("A full IMG interview day: program director, residents, faculty and chair"), listing the four in order. Find them by the `img-residency-template` tag.
  - Each one keeps its own start button and report, and shows the matching "Questions you could ask…" list.
