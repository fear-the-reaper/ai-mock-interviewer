-- AMI-34: starter content shared with every signed-in user (Manager decision; the
-- architecture document is silent). A row with `owner_id is null` is shared: every authenticated
-- user can read it through the Data API and nobody can write it there, because the 0001 insert,
-- update and delete policies compare `(select auth.uid())` with owner_id, which never equals null.
-- The backend (service role, which bypasses RLS) enforces the same rules in its own queries:
-- lists return own + shared rows, DELETE on a shared row is 403, interviews may use shared ids.
--
-- No new index: the 0001 btree indexes on (owner_id, created_at desc) also hold the null-owner
-- rows, so `owner_id is null` and the API's `owner_id = $uid or owner_id is null` use them.
--
-- Idempotent, safe to run more than once: the policies are dropped before they are created, and
-- the starter rows use fixed ids with `on conflict (id) do nothing`.
-- Data: backend/samples/general-bank-v2.json and backend/samples/general-rubric.json, verbatim.
-- Apply: Supabase SQL editor, or `supabase db push` from backend/ (see backend/README.md).

drop policy if exists "banks: shared select" on public.question_banks;
create policy "banks: shared select" on public.question_banks
  for select to authenticated
  using (owner_id is null);

drop policy if exists "rubrics: shared select" on public.rubrics;
create policy "rubrics: shared select" on public.rubrics
  for select to authenticated
  using (owner_id is null);

-- Starter bank: "General interview" (intro and feedback stages, 4 questions).
insert into public.question_banks (id, owner_id, data)
values (
  '1535b66f-1066-4e6c-9cd4-082387b2cd72',
  null,
  $starter${
  "title": "General interview",
  "intro": {
    "opening": "Hi{name_clause}, thanks for joining. I'll be your interviewer today. We'll start with a little about you, then I'll ask you {question_count} questions, and at the end I'll give you some quick feedback.",
    "question": "To begin, tell me about yourself: what you do now, your background, and the kind of role you're preparing for.",
    "max_followups": 2
  },
  "closing": "That's all my questions{name_clause}. Give me a moment while I put your feedback together.",
  "questions": [
    {
      "id": "challenge",
      "text": "Tell me about a challenge you faced recently and how you handled it.",
      "key_points": [
        "A specific situation with context, not a generality",
        "The actions they personally took, with reasoning",
        "The outcome, and what they would do differently"
      ]
    },
    {
      "id": "disagreement",
      "text": "Describe a time you worked with a difficult teammate or had a disagreement. What happened?",
      "key_points": [
        "Describes the other person's view fairly",
        "How they communicated and sought common ground",
        "How it was resolved and what the relationship was like afterwards"
      ]
    },
    {
      "id": "mistake",
      "text": "Tell me about a mistake you made and what you learned from it.",
      "key_points": [
        "Owns a real mistake rather than a disguised strength",
        "What they did to fix or limit the damage",
        "A concrete change in how they work since"
      ]
    },
    {
      "id": "why-this",
      "text": "Why are you interested in this role, and what are you looking for next?",
      "key_points": [
        "Specific reasons tied to the role or team, not generic enthusiasm",
        "Clear idea of what they want to learn or do next",
        "Realistic fit between their goals and the role"
      ]
    }
  ]
}$starter$::jsonb
)
on conflict (id) do nothing;

-- Starter rubric: "General interview" (4 criteria).
insert into public.rubrics (id, owner_id, data)
values (
  'ffda1b09-0631-4f76-8c14-036436fe61b0',
  null,
  $starter${
  "title": "General interview",
  "criteria": [
    {
      "id": "relevance",
      "name": "Relevance & specificity",
      "weight": 2,
      "description": "Answers the question that was asked with concrete, specific examples from real experience; no generic statements"
    },
    {
      "id": "structure",
      "name": "Structure",
      "weight": 1,
      "description": "Easy to follow: situation, action, result; concise, no rambling or repetition"
    },
    {
      "id": "reflection",
      "name": "Self-awareness & reflection",
      "weight": 1,
      "description": "Honest about their own part, draws a real lesson or insight, shows how they have changed"
    },
    {
      "id": "communication",
      "name": "Communication",
      "weight": 1,
      "description": "Clear and confident spoken delivery; appropriate detail; answers land without prompting"
    }
  ]
}$starter$::jsonb
)
on conflict (id) do nothing;
