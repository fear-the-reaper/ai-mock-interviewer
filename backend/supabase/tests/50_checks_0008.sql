-- Checks after 0008 (AMI-64, applied twice by check_migrations.sh): every residency starter
-- question and interview has an interview-type tag and the general ones have none, the IMG
-- Residency Template is exactly its four interviews (PD, resident, faculty, chair) in order with 6
-- questions each, ask_questions holds the 66 curated questions, and a signed-in user can read it
-- but nobody can write it through the Data API. Any failed check raises (ON_ERROR_STOP), so the
-- script exits 1.
\set ON_ERROR_STOP 1
do $$
declare
  types constant text[] := array['pd-interview', 'resident-interview', 'faculty-interview',
                                 'chair-interview'];
  n int;
begin
  select count(*) into n from public.questions
  where owner_id is null and 'residency' = any (tags) and tags && types;
  if n <> 241 then raise exception 'expected 241 typed residency starter questions, found %', n; end if;
  if exists (select 1 from public.questions where owner_id is null and not 'residency' = any (tags)
             and tags && types) then
    raise exception 'a general starter question has an interview-type tag';
  end if;
  select count(*) into n from public.interviews
  where owner_id is null and 'residency' = any (tags) and tags && types;
  if n <> 18 then raise exception 'expected 18 typed residency starter interviews, found %', n; end if;
  if exists (select 1 from public.interviews where owner_id is null and not 'residency' = any (tags)
             and tags && types) then
    raise exception 'the general starter interview has an interview-type tag';
  end if;
  -- appending never duplicates a tag
  if exists (select 1 from public.questions q where q.owner_id is null
             and cardinality(q.tags) <> (select count(distinct t) from unnest(q.tags) t)) then
    raise exception 'a starter question has a duplicate tag';
  end if;
  -- the IMG Residency Template: exactly these four, newest first in this order, one per type
  if (select array_agg(i.title order by i.created_at desc, i.id) from public.interviews i
      where i.owner_id is null and 'img-residency-template' = any (i.tags))
     <> array['IMG Residency Template: PD interview', 'IMG Residency Template: resident interview',
              'IMG Residency Template: faculty interview', 'IMG Residency Template: chair interview']
  then
    raise exception 'the IMG Residency Template is not its four interviews in order';
  end if;
  select count(*) into n
  from (values ('IMG Residency Template: PD interview', 'pd-interview', 'Dr. Anita Kapoor, %'),
               ('IMG Residency Template: resident interview', 'resident-interview', 'Dr. Samuel Okoye, %'),
               ('IMG Residency Template: faculty interview', 'faculty-interview', 'Dr. Laura Chen, %'),
               ('IMG Residency Template: chair interview', 'chair-interview', 'Dr. Robert Hayes, %'))
       as v(title, type, persona)
  join public.interviews i on i.owner_id is null and i.title = v.title
  join public.rubrics r on r.id = i.rubric_id and r.data->>'title' = 'Residency interview'
  where i.tags = array['residency', 'img', 'img-residency-template', v.type]
    and i.interviewer_persona like v.persona
    and (select array_agg(it.position order by it.position) from public.interview_items it
         where it.interview_id = i.id) = array[1, 2, 3, 4, 5, 6];
  if n <> 4 then raise exception 'expected the 4 template interviews with 6 questions each, found %', n; end if;
  -- each template interview's questions carry its type, and no question is used twice
  if exists (select 1 from public.interviews i
             join public.interview_items it on it.interview_id = i.id
             join public.questions q on q.id = it.question_id
             where i.owner_id is null and 'img-residency-template' = any (i.tags)
               and not i.tags[4] = any (q.tags)) then
    raise exception 'a template interview has a question without its type';
  end if;
  if (select count(distinct it.question_id) from public.interview_items it
      join public.interviews i on i.id = it.interview_id
      where i.owner_id is null and 'img-residency-template' = any (i.tags)) <> 24 then
    raise exception 'the template repeats a question';
  end if;
  -- ask_questions: 66 rows, each with 1 to 4 known types, none about ranking
  select count(*) into n from public.ask_questions;
  if n <> 66 then raise exception 'expected 66 ask_questions, found %', n; end if;
  if exists (select 1 from public.ask_questions where not who <@ types or cardinality(who) = 0
             or text ~* '\mrank') then
    raise exception 'an ask_question has an unknown type or asks about ranking';
  end if;
  select count(*) into n from pg_policies
  where schemaname = 'public' and tablename = 'ask_questions';
  if n <> 1 then raise exception 'ask_questions should have exactly 1 policy, found %', n; end if;
  if not (select relrowsecurity from pg_class where oid = 'public.ask_questions'::regclass) then
    raise exception 'RLS is off on ask_questions';
  end if;
  if has_table_privilege('authenticated', 'public.ask_questions', 'insert')
     or has_table_privilege('authenticated', 'public.ask_questions', 'update')
     or has_table_privilege('authenticated', 'public.ask_questions', 'delete')
     or has_table_privilege('anon', 'public.ask_questions', 'select') then
    raise exception 'ask_questions must be select-only for authenticated and closed to anon';
  end if;
end
$$;

-- as a signed-in user: reads every row, and every write fails or touches nothing
\set ON_ERROR_STOP 0
set role authenticated;
select set_config('request.jwt.claim.sub', '11111111-1111-1111-1111-111111111111', false);
select 'u1 sees ask_questions' as t, count(*) from public.ask_questions;          -- 66
insert into public.ask_questions (text, who) values ('mine', '{pd-interview}');   -- permission error
update public.ask_questions set text = 'hacked';                                  -- permission error
delete from public.ask_questions;                                                 -- permission error
reset role;
set role anon;
select count(*) from public.ask_questions;                                        -- permission error
reset role;
\set ON_ERROR_STOP 1

select t as type, count(*) as questions
from public.questions q, unnest(q.tags) t
where q.owner_id is null and t like '%-interview'
group by t order by t;                                    -- chair 28, faculty 113, pd 130, resident 87
select w as who, count(*) as ask_questions
from public.ask_questions a, unnest(a.who) w
group by w order by w;                                    -- chair 2, faculty 9, pd 43, resident 52
select i.title, i.tags, (select count(*) from public.interview_items it where it.interview_id = i.id) as questions
from public.interviews i
where i.owner_id is null and 'img-residency-template' = any (i.tags)
order by i.created_at desc;
