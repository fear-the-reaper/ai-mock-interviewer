-- AI Mock Interviewer: initial schema.
-- Tables are verbatim from the architecture document, "Data model"; constraints, indexes and
-- the RLS policy shape follow the Supabase Postgres best-practice rules (see DECISIONS.md).
-- Apply with `supabase db push` or paste into the Supabase SQL editor (see backend/README.md).
-- Nothing has been deployed yet, so this file is edited in place rather than amended by 0002.

create table public.question_banks (
  id          uuid primary key default gen_random_uuid(),
  owner_id    uuid references auth.users on delete cascade,
  data        jsonb not null,          -- bank JSON, validated
  created_at  timestamptz not null default now()
);

create table public.rubrics (
  id          uuid primary key default gen_random_uuid(),
  owner_id    uuid references auth.users on delete cascade,
  data        jsonb not null,          -- rubric JSON, validated
  created_at  timestamptz not null default now()
);

create table public.interviews (
  id               uuid primary key default gen_random_uuid(),
  user_id          uuid not null references auth.users on delete cascade,
  bank_snapshot    jsonb not null,
  rubric_snapshot  jsonb not null,     -- includes step-2 edits
  status           text not null,      -- IN_PROGRESS | ANALYZING | COMPLETE | CANCELLED | ABORTED | FAILED
  started_at       timestamptz not null default now(),
  ended_at         timestamptz
);

create table public.interview_questions (
  interview_id  uuid not null references public.interviews on delete cascade,
  position      int  not null,
  question_id   text not null,         -- id in bank_snapshot
  asked_text    text not null,         -- from Live's output transcript
  followups     jsonb not null default '[]',
  result        jsonb,                 -- grading JSON (section 8)
  score         numeric(4,2),          -- computed by the backend
  metrics       jsonb,                 -- delivery metrics
  status        text not null,         -- graded | no_answer | ungraded
  prompt_version text,                 -- grading prompt used, for regrade comparisons
  primary key (interview_id, position)
);

create table public.reports (
  interview_id   uuid primary key references public.interviews on delete cascade,
  overall_score  numeric(4,2),
  criteria       jsonb not null,       -- per-criterion averages
  analysis       jsonb not null,       -- final analysis text fields
  prompt_version text not null,
  created_at     timestamptz not null default now()
);

-- Constraints (additions the document does not specify).
alter table public.interviews add constraint interviews_status_check
  check (status in ('IN_PROGRESS','ANALYZING','COMPLETE','CANCELLED','ABORTED','FAILED'));
alter table public.interview_questions add constraint interview_questions_status_check
  check (status in ('graded','no_answer','ungraded'));
alter table public.interview_questions add constraint interview_questions_position_check
  check (position >= 1);
alter table public.interview_questions add constraint interview_questions_score_check
  check (score is null or (score >= 1 and score <= 5));
alter table public.reports add constraint reports_overall_score_check
  check (overall_score is null or (overall_score >= 1 and overall_score <= 5));
-- jsonb shape guards: the backend validates content with Pydantic; the database only rejects
-- the wrong top-level type so a bad write can never poison a snapshot.
alter table public.question_banks add constraint question_banks_data_object_check
  check (jsonb_typeof(data) = 'object');
alter table public.rubrics add constraint rubrics_data_object_check
  check (jsonb_typeof(data) = 'object');
alter table public.interviews add constraint interviews_snapshots_object_check
  check (jsonb_typeof(bank_snapshot) = 'object' and jsonb_typeof(rubric_snapshot) = 'object');
alter table public.interview_questions add constraint interview_questions_followups_array_check
  check (jsonb_typeof(followups) = 'array');
alter table public.reports add constraint reports_json_object_check
  check (jsonb_typeof(criteria) = 'object' and jsonb_typeof(analysis) = 'object');

-- Indexes: every column used by an RLS policy or a list query, in the order the queries sort.
create index question_banks_owner_created_idx on public.question_banks (owner_id, created_at desc);
create index rubrics_owner_created_idx        on public.rubrics (owner_id, created_at desc);
create index interviews_user_started_idx      on public.interviews (user_id, started_at desc);
-- interview_questions (interview_id, position) and reports (interview_id) are covered by their
-- primary keys, which also serve the policy subqueries below.

-- Row-level security. The backend writes with the server key (service_role), which bypasses RLS;
-- signed-in users manage only their own banks and rubrics and read only their own interviews,
-- questions and reports. Policies are per operation, scoped `to authenticated`, and wrap the
-- caller's uid in a subselect so it is evaluated once per query rather than once per row.
alter table public.question_banks       enable row level security;
alter table public.rubrics              enable row level security;
alter table public.interviews           enable row level security;
alter table public.interview_questions  enable row level security;
alter table public.reports              enable row level security;

create policy "banks: owner select" on public.question_banks
  for select to authenticated
  using ((select auth.uid()) = owner_id);
create policy "banks: owner insert" on public.question_banks
  for insert to authenticated
  with check ((select auth.uid()) = owner_id);
create policy "banks: owner update" on public.question_banks
  for update to authenticated
  using ((select auth.uid()) = owner_id)
  with check ((select auth.uid()) = owner_id);
create policy "banks: owner delete" on public.question_banks
  for delete to authenticated
  using ((select auth.uid()) = owner_id);

create policy "rubrics: owner select" on public.rubrics
  for select to authenticated
  using ((select auth.uid()) = owner_id);
create policy "rubrics: owner insert" on public.rubrics
  for insert to authenticated
  with check ((select auth.uid()) = owner_id);
create policy "rubrics: owner update" on public.rubrics
  for update to authenticated
  using ((select auth.uid()) = owner_id)
  with check ((select auth.uid()) = owner_id);
create policy "rubrics: owner delete" on public.rubrics
  for delete to authenticated
  using ((select auth.uid()) = owner_id);

create policy "interviews: owner select" on public.interviews
  for select to authenticated
  using ((select auth.uid()) = user_id);

create policy "interview_questions: owner select via interview" on public.interview_questions
  for select to authenticated
  using (exists (
    select 1 from public.interviews i
    where i.id = interview_id and i.user_id = (select auth.uid())
  ));

create policy "reports: owner select via interview" on public.reports
  for select to authenticated
  using (exists (
    select 1 from public.interviews i
    where i.id = interview_id and i.user_id = (select auth.uid())
  ));

-- The anon role gets no policies, so an unauthenticated Data API request sees nothing.
