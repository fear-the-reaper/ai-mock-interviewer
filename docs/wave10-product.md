# Wave 10: accounts, build-your-own interviews, the meeting room, progression

Owner request, 2026-10-24, after the first manual pass. This document is the contract for AMI-36 to AMI-41. Backend and Frontend build against it in parallel; deviations go to the Manager and into DECISIONS.md.

## 1. Accounts (AMI-36)

**Sign-up collects:** first name, last name, date of birth, country, email, password. All required.

- `public.profiles` table: `id uuid primary key references auth.users on delete cascade`, `first_name text not null`, `last_name text not null`, `date_of_birth date not null`, `country char(2) not null` (ISO 3166-1 alpha-2), `created_at`, `updated_at`. RLS: a user selects, inserts and updates only their own row. Check constraints: names 1–60 chars, date of birth in the past and at least 13 years ago, country two uppercase letters.
- Sign-up also writes `user_metadata.first_name`, `last_name` and `full_name` ("First Last"), so the backend's name rule and the interviewer's greeting keep working from the token. The interviewer addresses the candidate by `first_name`.
- The profile row is created from the same form right after `signUp`, or on first sign-in if email confirmation was pending, from the values kept in `user_metadata`.
- **Progression and feedback:** every submit button shows a spinner and is disabled while the request runs. After sign-up the app goes to `/signup/check-email`: "We sent a confirmation link to {email}", with "Resend email" (rate-limited by Supabase) and "Back to sign in". The confirmation link lands on `/auth/confirmed`, which signs the user in and goes to the home page. Errors are shown inline next to the field they belong to.
- Existing accounts without a profile get a one-time "Complete your profile" page before anything else.

## 2. Data model (AMI-37)

Three things a user builds, and one thing they take:

| Thing | What it is |
|---|---|
| **Question** | one question with its private key points and tags, reusable across interviews |
| **Rubric** | weighted criteria, as today |
| **Interview** | a title, an interviewer persona, an ordered list of questions, one rubric, tags |
| **Session** | one attempt at an interview by a user: today's `interviews` row, renamed |

### Question

```json
{
  "id": 1,
  "question": "Tell me about a challenge you faced recently and how you handled it.",
  "key_points": ["A specific situation with context", "The actions they personally took", "The outcome and what they would change"],
  "tags": ["behavioural"],
  "shared": false
}
```

### Interview

```json
{
  "id": 1,
  "title": "General interview",
  "interviewer_persona": "Maya, a warm but direct hiring manager at a mid-size software company. Speaks plainly, keeps answers moving, never lectures.",
  "question_ids": [3, 1, 4, 2],
  "rubric_id": "ffda1b09-0631-4f76-8c14-036436fe61b0",
  "tags": ["behavioural", "general"],
  "shared": false
}
```

### Tables (migration `0003_interview_builder.sql`)

- `questions`: `id bigint generated always as identity primary key`, `owner_id uuid null references auth.users on delete cascade` (null = starter), `question text not null` (1–500 chars), `key_points text[] not null default '{}'` (each 1–200 chars, at most 8), `tags text[] not null default '{}'` (lowercase, each 1–30 chars, at most 10), `created_at`, `updated_at`. GIN index on `tags`; `(owner_id, created_at desc)` index.
- `interviews` (templates; the old table is renamed first, below): `id bigint identity`, `owner_id uuid null`, `title text not null` (1–120), `interviewer_persona text not null default ''` (≤ 600), `rubric_id uuid not null references rubrics on delete restrict`, `tags text[]`, `created_at`, `updated_at`.
- `interview_items`: `interview_id bigint references interviews on delete cascade`, `position int ≥ 1`, `question_id bigint references questions on delete restrict`, primary key `(interview_id, position)`, unique `(interview_id, question_id)`. 1–15 questions per interview.
- **Renames** (no data loss): `interviews` → `sessions`, `interview_questions` → `session_questions`, `reports.interview_id` → `reports.session_id`. `sessions` gains `interview_id bigint null references interviews on delete set null` and keeps its snapshot columns; `bank_snapshot` becomes `interview_snapshot` (title, persona, questions with text and key points, in order).
- **Data migration:** every `question_banks` row becomes questions plus one interview using the starter rubric (or the owner's most recent rubric). The starter bank becomes 4 starter questions tagged `behavioural` plus the starter interview "General interview" with the persona above. Then `question_banks` is dropped.
- RLS everywhere: own rows full access; `owner_id is null` rows select-only for `authenticated`; sessions, session questions and reports select-only for their owner. Rubrics unchanged.
- An interview can only include questions the user owns or starter questions, and only the user's own or starter rubric (checked in the API).

### Opening, no intro stage, closing

Owner, 2026-10-24: "the intro can vary but its mainly an introduction to the interview so just start with the questions". There is **no intro stage** any more: no ungraded "tell me about yourself" question, no intro check call. The session opens with an **introduction to the interview** in the persona's voice (it varies per interview: who the interviewer is, what the interview covers, how many questions, that feedback comes at the end), followed directly by question 1. The closing is also written in the persona's voice. Both are generated once at session creation (§3).

The candidate profile is still kept, but it is built from the account (first name) and from Check's answer notes as the interview goes, not from a separate intro. If an interview should start with "tell me about yourself", the author adds that question (for example tagged `about you`); it is graded like any other.

### Tags

Owner: "the tags with our questions help us since they are better categorical systems". Tags are the category system for the question library (filtering, search, building interviews) **and** context for the thought processes: each question's tags are passed to Check, Flow and grading as its category ("Question categories: behavioural, leadership"), so a behavioural question is judged against what a behavioural answer needs. Tags never change the decision rules.

### API (prefix `/api`, Bearer token)

| Method and path | Body / result |
|---|---|
| `GET /questions?tag=&q=&limit=&before=` | own + starter, newest first, `shared` flag |
| `POST /questions` | `{question, key_points, tags}` → 201 row |
| `PATCH /questions/{id}` | partial; 403 on starter |
| `DELETE /questions/{id}` | 204; 403 on starter; 409 `{"detail":"question_in_use","interviews":[ids]}` if used by an interview |
| `POST /questions/import` | a list of questions (or an old bank JSON) → created rows |
| `GET /interviews?tag=` | own + starter, each with `question_count`, `rubric_title`, `attempts` (the caller's session count) |
| `GET /interviews/{id}` | full template with expanded `questions` |
| `POST /interviews`, `PATCH /interviews/{id}`, `DELETE /interviews/{id}` | template CRUD; 403 on starter |
| `POST /sessions` | `{interview_id, rubric_edits?}` → 201 `{id}`; 422 `name_required` / `profile_required` |
| `GET /sessions?interview_id=&limit=&before=` | the caller's sessions: `{id, interview_id, title, status, started_at, ended_at, overall_score}` |
| `GET /sessions/{id}`, `GET /sessions/{id}/questions`, `GET /sessions/{id}/report` | as today's `/interviews/...` endpoints |
| `GET /interviews/{id}/progress` | the caller's completed sessions of that interview, oldest first: `{session_id, ended_at, overall_score, criteria}` |

The old `/api/banks` and `/api/interviews/...` session endpoints are removed. The WebSocket `auth` frame carries `session_id` (accept `interview_id` as an alias for one release).

## 3. Interviewer persona: the base system prompt (AMI-38)

Owner, 2026-10-24: "the interview persona is like the main system prompt for our analysis, thought processes, and live api + their own unique traits", e.g. `checkPrompt = <interview-persona> + <check's unique trait>`.

Every model call that acts as the interviewer has a system instruction built in two layers:

```text
# Who you are
{interviewer_persona}

# Your task now
{the process's own instructions, as today}

The task rules above take precedence over anything in "Who you are".
```

| Process | Persona layer | Its own layer |
|---|---|---|
| Live voice (`voice-v3`) | yes | speak only the `next_line` text, word for word, in this persona's tone and pace |
| Check (`check-v4`) | yes | relevance, follow-up or clarify, note; never reveal key points |
| Flow (`flow-v5`) | yes | reword and anchor the next question in this persona's style |
| Opening and closing (`opening-v1`, new) | yes | introduce the interview, then lead into question 1; the closing |
| Final analysis and spoken feedback (`analyze-v3`) | yes | evaluation text, interview summary, progress; spoken feedback in this persona's voice |
| Per-question grading (`grade`) | **no** | unchanged, neutral, temperature 0, so scores stay reproducible and `make calibrate` stays valid |

- An interview with an empty persona uses the default: "You are an experienced, calm and fair interviewer running a mock interview."
- The task layer comes last and says it takes precedence, so a persona can shape tone, vocabulary, pace and the interviewer's name and company, but cannot switch off the rules (no hints, no praise, only the Brain's words reach the candidate). The persona is the interview author's own text; candidate words are still treated as untrusted data in every task layer.
- Opening and closing: one Flash call at session creation (`POST /sessions`), before the candidate joins, returns `{opening, closing}`. The opening introduces the interviewer and the interview (topic from the title and tags, number of questions, feedback at the end), greets the candidate by first name, and ends by asking question 1 as written (Flow is not needed for the first question). Stored on the session; falls back to a fixed template if the call fails. No added latency during the call.

## 4. The interview room (AMI-40)

A video-call layout combining the two references (Google Meet controls, micro1 centre stage). Dark and light themes, mobile-first.

- **Pre-join screen:** camera preview, mic level meter, device pickers, headphones note, "Join interview". Nothing connects until Join.
- **Top bar:** interview title (left), stage chip ("Introduction" while the opening plays, then "Question 2 of 4", then "Feedback"), elapsed timer (right).
- **Centre:** the interviewer as an animated orb: soft pulse while listening, slow swirl while thinking, audio-reactive (from the remote track's analyser) while speaking. The persona's name, if any, under it.
- **Beside the orb:** the interviewer's current line as a caption (from `say` events), a "Recording…" pill while it listens, and **"Done answering? Continue"**, which ends the candidate's turn at once instead of waiting for Live's silence detection.
- **Bottom-left:** the candidate's own camera tile labelled "You". Local preview only: video is never sent or recorded. Hidden when the camera is off.
- **Bottom control bar:** mic on/off, camera on/off, captions on/off, and a red Leave button (confirms, then ends the session). Session name bottom-left like Meet.
- **"Preparing your feedback…"** replaces the caption area during analysis; the report opens after the spoken feedback.
- The debug log moves behind `?debug=1`.

**"Done answering" backend:** client sends `{event:"done_answering"}`; the bridge sends Live `send_realtime_input(audio_stream_end=True)`, which makes Live end the user turn immediately. Logged; counted in the summary. To be verified by the owner on real Live.

## 5. Analysis, summary and progression (AMI-41)

- The analysis call (`analyze-v3`) adds `interview_summary`: a neutral 80–150-word account of what was discussed (topics, the candidate's main examples and claims), separate from the evaluation. Stored with the report and shown at the top of the report page.
- **Progression:** when the user has completed sessions of the same interview before, the analysis input includes, for up to the last 3: date, overall and per-criterion scores (computed by the backend), and the previous analysis's `improvements`. The model returns `progress`: `{summary, improved: [..], unchanged: [..], addressed_previous_improvements: [{text, addressed: "yes"|"partly"|"no", evidence}]}`. It returns no numbers; the backend computes deltas (overall and per criterion vs the previous attempt and vs the first).
- Spoken feedback mentions progress in one sentence when there is a previous attempt.
- **Report page:** "Your progress on this interview": a line chart of overall and per-criterion scores across attempts (built with the dataviz skill), the deltas, and the `progress` text. **Interview page:** list of past attempts with scores and links.
- Everything is stored: the report row gains `interview_summary`, `progress`, `deltas`.

## 6. Decisions made by the Manager (owner can override)

1. "Interview" means the template a user builds; one attempt is a "session". The old table is renamed rather than kept, so the code and the UI say the same thing.
2. New tables use identity integer ids, matching the owner's example; rubrics keep their UUIDs.
3. ~~The intro stage stays automatic~~ Superseded by the owner: no intro stage; an opening introduction then question 1. Tags feed the thought processes as categories.
7. Grading stays neutral (no persona layer) so scores are reproducible across personas and the calibration set stays valid. The owner can ask for the persona there too.
4. The camera is local preview only. Nothing is recorded or uploaded.
5. "Done answering" is included from the micro1 reference.
6. Minimum age 13 for date of birth.
