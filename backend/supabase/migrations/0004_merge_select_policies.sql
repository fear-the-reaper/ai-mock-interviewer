-- Supabase performance advisor, after 0003 (2026-10-25): "multiple permissive SELECT policies"
-- for `authenticated` on questions, interviews and rubrics. Postgres evaluates every permissive
-- policy for each row, so the owner-select and shared-select pairs become one policy each, with
-- the same meaning: the caller's own rows, plus starter rows (owner_id null).
-- Insert, update and delete policies are unchanged (owner only), so starter rows stay read-only.
-- Idempotent: every policy is dropped if it exists before the merged one is created.

drop policy if exists "questions: owner select" on public.questions;
drop policy if exists "questions: shared select" on public.questions;
drop policy if exists "questions: select own or shared" on public.questions;
create policy "questions: select own or shared" on public.questions
  for select to authenticated
  using (owner_id is null or (select auth.uid()) = owner_id);

drop policy if exists "interviews: owner select" on public.interviews;
drop policy if exists "interviews: shared select" on public.interviews;
drop policy if exists "interviews: select own or shared" on public.interviews;
create policy "interviews: select own or shared" on public.interviews
  for select to authenticated
  using (owner_id is null or (select auth.uid()) = owner_id);

drop policy if exists "rubrics: owner select" on public.rubrics;
drop policy if exists "rubrics: shared select" on public.rubrics;
drop policy if exists "rubrics: select own or shared" on public.rubrics;
create policy "rubrics: select own or shared" on public.rubrics
  for select to authenticated
  using (owner_id is null or (select auth.uid()) = owner_id);
