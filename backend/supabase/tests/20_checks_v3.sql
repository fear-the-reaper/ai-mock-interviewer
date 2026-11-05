-- Checks after 0003 (run as the authenticated role, then as the owner): RLS on every new
-- table, the check constraints, a question in use, and deleting an account. Errors marked in the
-- comments are expected. Counts include 0006's residency starters (44 questions, 8 interviews,
-- 44 items, 1 rubric), 0007's IMG bank (197 questions, 6 interviews, 36 items) and 0008's IMG
-- Residency Template (4 interviews, 24 items).
\set ON_ERROR_STOP 0
set role authenticated; select set_config('request.jwt.claim.sub', '11111111-1111-1111-1111-111111111111', false);
select 'u1 sees questions' t, count(*) from public.questions;            -- 4 + 44 + 197 starter + 2 own = 247
select 'u1 sees interviews', count(*) from public.interviews;           -- 1 + 8 + 6 + 4 starter + own = 20
select 'u1 sees items', count(*) from public.interview_items;          -- 4 + 44 + 36 + 24 + 2 = 110
select 'u1 sees sessions', count(*) from public.sessions;              -- 2
select 'u1 sees rubrics', count(*) from public.rubrics;                -- 2 own + 2 starter = 4
update public.rubrics set data = '{}' where owner_id is null;           -- 0 rows (read-only)
update public.questions set question = 'hacked' where owner_id is null; -- 0 rows
delete from public.questions where owner_id is null;                    -- 0 rows
select 'starter intact', count(*) from public.questions where owner_id is null and question <> 'hacked';
insert into public.questions (owner_id, question) values ('22222222-2222-2222-2222-222222222222', 'not mine'); -- RLS error
insert into public.questions (owner_id, question, tags) values ('11111111-1111-1111-1111-111111111111', 'mine', '{Behavioural}'); -- tags check error
insert into public.questions (owner_id, question, key_points) values ('11111111-1111-1111-1111-111111111111', 'mine', '{a,b,c,d,e,f,g,h,i}'); -- 9 kp error
insert into public.questions (owner_id, question, tags) values ('11111111-1111-1111-1111-111111111111', 'mine ok', '{leadership}') returning id, updated_at = created_at as fresh;
insert into public.interviews (owner_id, title, rubric_id) values ('11111111-1111-1111-1111-111111111111', 'uses u2 rubric', 'aaaaaaaa-0000-0000-0000-000000000003'); -- RLS error
insert into public.interviews (owner_id, title, rubric_id) values ('11111111-1111-1111-1111-111111111111', 'mine', 'ffda1b09-0631-4f76-8c14-036436fe61b0') returning id;
insert into public.interview_items values (1, 5, 5);                     -- starter interview: RLS error
insert into public.interview_items values (2, 3, 7);                     -- u2's question: RLS error
insert into public.interview_items values (2, 3, 1) returning *;         -- starter question in own interview: ok
insert into public.interview_items values (2, 16, 2);                    -- position > 15 error
update public.questions set question = 'mine edited' where question = 'mine ok' returning updated_at > created_at as touched;
insert into public.profiles values ('11111111-1111-1111-1111-111111111111', 'Sam', 'Lee', current_date - interval '10 years', 'GB'); -- age error
insert into public.profiles values ('11111111-1111-1111-1111-111111111111', 'Sam', 'Lee', '1990-05-01', 'gb'); -- country error
insert into public.profiles (id, first_name, last_name, date_of_birth, country) values ('22222222-2222-2222-2222-222222222222', 'X', 'Y', '1990-05-01', 'GB'); -- RLS error
insert into public.profiles (id, first_name, last_name, date_of_birth, country) values ('11111111-1111-1111-1111-111111111111', 'Sam', 'Lee', '1990-05-01', 'GB') returning id;
reset role;
set role anon; select 'anon sees questions', count(*) from public.questions; reset role;
-- the bank archive: only the owner / service role reads it
select 'archive kept (owner)', count(*) from public.question_banks_archive;
set role authenticated; select count(*) from public.question_banks_archive; reset role;  -- permission error
set role anon; select count(*) from public.question_banks_archive; reset role;            -- permission error
set role service_role; select 'archive (service role)', count(*) from public.question_banks_archive; reset role;
-- service role / owner: a question in use cannot be deleted; an account can
delete from public.questions where id = 5;                               -- FK error (in use)
delete from auth.users where id = '11111111-1111-1111-1111-111111111111';  -- cascades
select 'after u1 deleted: questions', count(*) from public.questions;    -- 9 + 1 - 3 = ...
select 'after u1 deleted: interviews', count(*) from public.interviews;
select 'starter rubric kept', count(*) from public.rubrics where owner_id is null;
