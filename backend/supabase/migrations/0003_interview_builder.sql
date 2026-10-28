-- AMI-37 data model v3 (docs/wave10-product.md §2), plus the columns AMI-36 (profiles), AMI-38
-- (persona-written opening and closing on the session) and AMI-41 (summary, progress and deltas
-- on the report) need, so the project is migrated once.
--
--   question   one reusable question with private key points and tags
--   interview  a template: title, interviewer persona, ordered questions, one rubric, tags
--   session    one attempt at an interview: the old `interviews` table, renamed
--
-- Order: 1. rename the old tables (no data loss)  2. helpers  3. new tables  4. move every
-- question_banks row into questions + one interview, then archive question_banks  5. RLS  6. the
-- columns for AMI-36/38/41.
-- Not idempotent (renames and a data move); it runs once through the migration history. It runs
-- in one transaction: any failure, including the data-move check, leaves the database unchanged.
-- Policy shape as in 0001/0002: per operation, `to authenticated`, `(select auth.uid())`.

-- ---- 1. sessions: the old interviews, renamed ------------------------------------------------
alter table public.interviews rename to sessions;
alter table public.sessions rename column bank_snapshot to interview_snapshot;
alter index public.interviews_pkey rename to sessions_pkey;
alter index public.interviews_user_started_idx rename to sessions_user_started_idx;
alter table public.sessions rename constraint interviews_status_check to sessions_status_check;
alter table public.sessions rename constraint interviews_snapshots_object_check
  to sessions_snapshots_object_check;
alter table public.sessions rename constraint interviews_user_id_fkey to sessions_user_id_fkey;

alter table public.interview_questions rename to session_questions;
alter table public.session_questions rename column interview_id to session_id;
alter index public.interview_questions_pkey rename to session_questions_pkey;
alter table public.session_questions rename constraint interview_questions_interview_id_fkey
  to session_questions_session_id_fkey;
alter table public.session_questions rename constraint interview_questions_status_check
  to session_questions_status_check;
alter table public.session_questions rename constraint interview_questions_position_check
  to session_questions_position_check;
alter table public.session_questions rename constraint interview_questions_score_check
  to session_questions_score_check;
alter table public.session_questions rename constraint interview_questions_followups_array_check
  to session_questions_followups_array_check;

alter table public.reports rename column interview_id to session_id;
alter table public.reports rename constraint reports_interview_id_fkey to reports_session_id_fkey;

-- The old policies keep working through the renames (they reference the table, not its name);
-- they are recreated below under the new names.
drop policy "interviews: owner select" on public.sessions;
drop policy "interview_questions: owner select via interview" on public.session_questions;
drop policy "reports: owner select via interview" on public.reports;

-- ---- 2. helpers ------------------------------------------------------------------------------
-- In a schema the Data API does not expose. Check constraints cannot hold subqueries, so the
-- per-element rules on text arrays live in immutable functions.
create schema if not exists private;
grant usage on schema private to authenticated, service_role;

create function private.text_items_ok(items text[], max_len int)
returns boolean
language sql
immutable
set search_path = ''
as $$
  select coalesce(bool_and(char_length(i) between 1 and max_len), true) from unnest(items) as i
$$;

-- Tags: lowercase, trimmed, 1-30 characters each.
create function private.tags_ok(tags text[])
returns boolean
language sql
immutable
set search_path = ''
as $$
  select coalesce(bool_and(t = lower(t) and t = btrim(t) and char_length(t) between 1 and 30), true)
  from unnest(tags) as t
$$;

create function private.touch_updated_at()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  new.updated_at := now();
  return new;
end
$$;

-- ---- 3. questions, interviews, interview_items --------------------------------------------------
create table public.questions (
  id          bigint generated always as identity primary key,
  owner_id    uuid references auth.users on delete cascade,   -- null = starter, shared
  question    text not null,
  key_points  text[] not null default '{}',
  tags        text[] not null default '{}',
  created_at  timestamptz not null default now(),
  updated_at  timestamptz not null default now(),
  constraint questions_question_length_check check (char_length(question) between 1 and 500),
  constraint questions_key_points_check
    check (cardinality(key_points) <= 8 and private.text_items_ok(key_points, 200)),
  constraint questions_tags_check check (cardinality(tags) <= 10 and private.tags_ok(tags))
);

create table public.interviews (
  id                   bigint generated always as identity primary key,
  owner_id             uuid references auth.users on delete cascade,   -- null = starter
  title                text not null,
  interviewer_persona  text not null default '',
  -- Deferred to commit rather than `restrict`: a rubric in use still cannot be deleted, but
  -- deleting an account removes its interviews and rubrics together (an immediate check fires
  -- while the account cascade has not yet removed the interviews; tested on Postgres 14).
  rubric_id            uuid not null references public.rubrics deferrable initially deferred,
  tags                 text[] not null default '{}',
  created_at           timestamptz not null default now(),
  updated_at           timestamptz not null default now(),
  constraint interviews_title_length_check check (char_length(title) between 1 and 120),
  constraint interviews_persona_length_check check (char_length(interviewer_persona) <= 600),
  constraint interviews_tags_check check (cardinality(tags) <= 10 and private.tags_ok(tags))
);

create table public.interview_items (
  interview_id  bigint not null references public.interviews on delete cascade,
  position      int not null,
  -- Deferred for the same reason as interviews.rubric_id: a question in use cannot be deleted.
  question_id   bigint not null references public.questions deferrable initially deferred,
  primary key (interview_id, position),
  constraint interview_items_question_unique unique (interview_id, question_id),
  -- at most 15 questions per interview; at least one is enforced by the API
  constraint interview_items_position_check check (position between 1 and 15)
);

create trigger questions_touch_updated_at before update on public.questions
  for each row execute function private.touch_updated_at();
create trigger interviews_touch_updated_at before update on public.interviews
  for each row execute function private.touch_updated_at();

create index questions_owner_created_idx  on public.questions (owner_id, created_at desc);
create index questions_tags_idx           on public.questions using gin (tags);
create index interviews_owner_created_idx on public.interviews (owner_id, created_at desc);
create index interviews_tags_idx          on public.interviews using gin (tags);
create index interviews_rubric_idx        on public.interviews (rubric_id);    -- FK check
create index interview_items_question_idx on public.interview_items (question_id);  -- FK, in use

-- A session may point at the interview it was taken from. Old sessions keep null: they were
-- started from banks, and a bank id was never stored on them.
alter table public.sessions
  add column interview_id bigint references public.interviews on delete set null;
-- FK action, the caller's attempts per interview, and progress (one interview, one user, by date).
create index sessions_interview_user_started_idx
  on public.sessions (interview_id, user_id, started_at desc);

-- ---- 4. data: every bank becomes questions plus one interview; then the banks go ---------------
-- The starter bank (owner null) becomes the starter questions, tagged `behavioural`, and the
-- starter interview "General interview" with the persona from the design. A user's bank becomes
-- that user's questions and an interview using their most recent rubric, or the starter rubric
-- when they have none. Question text, key points (first 8) and the bank order are kept.
do $$
declare
  starter_rubric constant uuid := 'ffda1b09-0631-4f76-8c14-036436fe61b0';
  starter_persona constant text :=
    'Maya, a warm but direct hiring manager at a mid-size software company. Speaks plainly, '
    'keeps answers moving, never lectures.';
  b record;
  q record;
  v_rubric uuid;
  v_interview bigint;
  v_question bigint;
  n_banks int;
  n_bank_questions int;
begin
  if not exists (select 1 from public.rubrics where id = starter_rubric and owner_id is null) then
    raise exception 'starter rubric % missing: apply 0002_shared_starters.sql first', starter_rubric;
  end if;
  for b in
    select id, owner_id, data, created_at from public.question_banks
    order by (owner_id is not null), created_at, id
  loop
    v_rubric := null;
    if b.owner_id is not null then
      select r.id into v_rubric from public.rubrics r
      where r.owner_id = b.owner_id order by r.created_at desc limit 1;
    end if;
    insert into public.interviews (owner_id, title, interviewer_persona, rubric_id, tags, created_at)
    values (
      b.owner_id,
      left(coalesce(nullif(btrim(b.data->>'title'), ''), 'Interview'), 120),
      case when b.owner_id is null then starter_persona else '' end,
      coalesce(v_rubric, starter_rubric),
      case when b.owner_id is null then array['behavioural', 'general'] else '{}'::text[] end,
      b.created_at
    )
    returning id into v_interview;
    for q in
      select e.value as item, e.ordinality as pos
      from jsonb_array_elements(b.data->'questions') with ordinality as e
      where e.ordinality <= 15
    loop
      insert into public.questions (owner_id, question, key_points, tags, created_at)
      values (
        b.owner_id,
        left(btrim(q.item->>'text'), 500),
        coalesce(
          (select array_agg(left(btrim(k.v), 200) order by k.n)
           from jsonb_array_elements_text(coalesce(q.item->'key_points', '[]'::jsonb))
             with ordinality as k(v, n)
           where btrim(k.v) <> '' and k.n <= 8),
          '{}'::text[]
        ),
        case when b.owner_id is null then array['behavioural'] else '{}'::text[] end,
        b.created_at
      )
      returning id into v_question;
      insert into public.interview_items (interview_id, position, question_id)
      values (v_interview, q.pos, v_question);
    end loop;
  end loop;
  -- Nothing may be lost: one interview per bank, one question per bank question (up to 15).
  select count(*), coalesce(sum(least(jsonb_array_length(data->'questions'), 15)), 0)
    into n_banks, n_bank_questions from public.question_banks;
  if (select count(*) from public.interviews) <> n_banks
     or (select count(*) from public.questions) <> n_bank_questions
     or (select count(*) from public.interview_items) <> n_bank_questions then
    raise exception 'bank migration incomplete: % banks, % questions expected', n_banks,
      n_bank_questions;
  end if;
end
$$;

-- Run the deferred foreign-key checks on the moved rows now (and clear them, so the table changes
-- below are allowed in this transaction).
set constraints all immediate;

-- The banks now live in questions + interviews (checked above). The table is kept as a private
-- archive, so their bank-only content (greeting, closing, intro text, question ids) stays
-- recoverable: no policies, RLS still on, no grants for anon / authenticated, so only the
-- service role reads it.
alter table public.question_banks rename to question_banks_archive;
drop policy "banks: owner select" on public.question_banks_archive;
drop policy "banks: owner insert" on public.question_banks_archive;
drop policy "banks: owner update" on public.question_banks_archive;
drop policy "banks: owner delete" on public.question_banks_archive;
drop policy "banks: shared select" on public.question_banks_archive;
alter table public.question_banks_archive enable row level security;
revoke all on public.question_banks_archive from anon, authenticated;

-- ---- 5. row-level security -------------------------------------------------------------------
alter table public.questions       enable row level security;
alter table public.interviews      enable row level security;
alter table public.interview_items enable row level security;

-- questions: own rows full access; starter rows (owner null) read-only.
create policy "questions: owner select" on public.questions
  for select to authenticated using ((select auth.uid()) = owner_id);
create policy "questions: shared select" on public.questions
  for select to authenticated using (owner_id is null);
create policy "questions: owner insert" on public.questions
  for insert to authenticated with check ((select auth.uid()) = owner_id);
create policy "questions: owner update" on public.questions
  for update to authenticated
  using ((select auth.uid()) = owner_id)
  with check ((select auth.uid()) = owner_id);
create policy "questions: owner delete" on public.questions
  for delete to authenticated using ((select auth.uid()) = owner_id);

-- interviews: as questions; a write must use the caller's own rubric or the starter one.
create policy "interviews: owner select" on public.interviews
  for select to authenticated using ((select auth.uid()) = owner_id);
create policy "interviews: shared select" on public.interviews
  for select to authenticated using (owner_id is null);
create policy "interviews: owner insert" on public.interviews
  for insert to authenticated
  with check (
    (select auth.uid()) = owner_id
    and exists (select 1 from public.rubrics r where r.id = rubric_id
                and (r.owner_id is null or r.owner_id = (select auth.uid())))
  );
create policy "interviews: owner update" on public.interviews
  for update to authenticated
  using ((select auth.uid()) = owner_id)
  with check (
    (select auth.uid()) = owner_id
    and exists (select 1 from public.rubrics r where r.id = rubric_id
                and (r.owner_id is null or r.owner_id = (select auth.uid())))
  );
create policy "interviews: owner delete" on public.interviews
  for delete to authenticated using ((select auth.uid()) = owner_id);

-- interview_items: readable with their interview; written only on the caller's own interview,
-- and only with the caller's own or starter questions.
create policy "interview_items: select via interview" on public.interview_items
  for select to authenticated
  using (exists (select 1 from public.interviews i where i.id = interview_id
                 and (i.owner_id is null or i.owner_id = (select auth.uid()))));
create policy "interview_items: owner insert" on public.interview_items
  for insert to authenticated
  with check (
    exists (select 1 from public.interviews i where i.id = interview_id
            and i.owner_id = (select auth.uid()))
    and exists (select 1 from public.questions q where q.id = question_id
                and (q.owner_id is null or q.owner_id = (select auth.uid())))
  );
create policy "interview_items: owner update" on public.interview_items
  for update to authenticated
  using (exists (select 1 from public.interviews i where i.id = interview_id
                 and i.owner_id = (select auth.uid())))
  with check (
    exists (select 1 from public.interviews i where i.id = interview_id
            and i.owner_id = (select auth.uid()))
    and exists (select 1 from public.questions q where q.id = question_id
                and (q.owner_id is null or q.owner_id = (select auth.uid())))
  );
create policy "interview_items: owner delete" on public.interview_items
  for delete to authenticated
  using (exists (select 1 from public.interviews i where i.id = interview_id
                 and i.owner_id = (select auth.uid())));

-- sessions, their questions and reports: read-only for their owner; only the backend (service
-- role, which bypasses RLS) writes them.
create policy "sessions: owner select" on public.sessions
  for select to authenticated using ((select auth.uid()) = user_id);
create policy "session_questions: owner select via session" on public.session_questions
  for select to authenticated
  using (exists (select 1 from public.sessions s where s.id = session_id
                 and s.user_id = (select auth.uid())));
create policy "reports: owner select via session" on public.reports
  for select to authenticated
  using (exists (select 1 from public.sessions s where s.id = session_id
                 and s.user_id = (select auth.uid())));

-- ---- 6. columns for AMI-36, AMI-38 and AMI-41 --------------------------------------------------
-- AMI-36: one profile per account (docs/wave10-product.md §1). `country` is text with a check
-- rather than char(2) (Postgres best practice; the same two uppercase letters either way).
create table public.profiles (
  id             uuid primary key references auth.users on delete cascade,
  first_name     text not null,
  last_name      text not null,
  date_of_birth  date not null,
  country        text not null,
  created_at     timestamptz not null default now(),
  updated_at     timestamptz not null default now(),
  constraint profiles_first_name_check check (char_length(btrim(first_name)) between 1 and 60),
  constraint profiles_last_name_check check (char_length(btrim(last_name)) between 1 and 60),
  -- in the past and at least 13 years ago (stays true as time passes, so dumps restore cleanly)
  constraint profiles_date_of_birth_check
    check (date_of_birth <= (current_date - interval '13 years')::date),
  constraint profiles_country_check check (country ~ '^[A-Z]{2}$')
);
create trigger profiles_touch_updated_at before update on public.profiles
  for each row execute function private.touch_updated_at();
alter table public.profiles enable row level security;
create policy "profiles: owner select" on public.profiles
  for select to authenticated using ((select auth.uid()) = id);
create policy "profiles: owner insert" on public.profiles
  for insert to authenticated with check ((select auth.uid()) = id);
create policy "profiles: owner update" on public.profiles
  for update to authenticated
  using ((select auth.uid()) = id)
  with check ((select auth.uid()) = id);

-- AMI-38: the opening and closing written in the persona's voice at session creation (null: the
-- built-in templates are used).
alter table public.sessions add column opening text, add column closing text;

-- AMI-41: the neutral interview summary, the model's progress text and the backend's deltas.
alter table public.reports
  add column interview_summary text,
  add column progress jsonb,
  add column deltas jsonb;
alter table public.reports add constraint reports_progress_object_check
  check ((progress is null or jsonb_typeof(progress) = 'object')
         and (deltas is null or jsonb_typeof(deltas) = 'object'));

-- The anon role still gets no policies, so an unauthenticated Data API request sees nothing.
