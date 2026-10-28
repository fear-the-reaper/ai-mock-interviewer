-- Checks after 0006 (AMI-46, applied twice by check_migrations.sh): the residency starters are
-- all there, shaped like "General interview", ordered after it, and visible to any signed-in user.
-- Any failed check raises (ON_ERROR_STOP), so the script exits 1.
\set ON_ERROR_STOP 1
do $$
declare
  v_rubric uuid;
  n int;
begin
  select id into v_rubric from public.rubrics
  where owner_id is null and data->>'title' = 'Residency interview';
  if (select count(*) from public.rubrics
      where owner_id is null and data->>'title' = 'Residency interview') <> 1 then
    raise exception 'expected one "Residency interview" starter rubric';
  end if;
  if (select string_agg(c->>'id' || ':' || (c->>'weight'), ',' order by o)
      from public.rubrics r, jsonb_array_elements(r.data->'criteria') with ordinality as x(c, o)
      where r.id = v_rubric)
     <> 'professionalism:2,communication:2,insight:1,teamwork:1,motivation:1' then
    raise exception 'rubric criteria or weights differ';
  end if;
  if exists (select 1 from public.rubrics r, jsonb_array_elements(r.data->'criteria') as c
             where r.id = v_rubric
               and (select count(*) from jsonb_object_keys(c)) <> 4) then
    raise exception 'each criterion has exactly id, name, weight, description';
  end if;

  select count(*) into n from public.interviews where owner_id is null and rubric_id = v_rubric;
  if n <> 8 then raise exception 'expected 8 residency starter interviews, found %', n; end if;
  if exists (select 1 from public.interviews
             where owner_id is null and rubric_id = v_rubric
               and not ('residency' = any (tags) and interviewer_persona like 'Dr. %, %')) then
    raise exception 'an interview lacks the residency tag or a "Dr. Name, role" persona';
  end if;

  select count(*) into n from public.questions where owner_id is null and 'residency' = any (tags);
  if n <> 44 then raise exception 'expected 44 residency starter questions, found %', n; end if;
  if exists (select 1 from public.questions
             where owner_id is null and 'residency' = any (tags) and cardinality(key_points) <> 3)
  then
    raise exception 'every residency question has 3 key points';
  end if;

  select count(*) into n
  from public.interview_items it join public.interviews i on i.id = it.interview_id
  where i.owner_id is null and i.rubric_id = v_rubric;
  if n <> 44 then raise exception 'expected 44 items, found %', n; end if;
  if exists (select 1 from public.interview_items it
             join public.interviews i on i.id = it.interview_id
             join public.questions q on q.id = it.question_id
             where i.rubric_id = v_rubric and (q.owner_id is not null
                                               or not ('residency' = any (q.tags)))) then
    raise exception 'a residency interview uses a question that is not a residency starter';
  end if;
  if exists (select 1 from public.interviews i
             where i.owner_id is null and i.rubric_id = v_rubric
               and (select array_agg(position order by position) from public.interview_items
                    where interview_id = i.id)
                   <> (select array_agg(g) from generate_series(1, (
                         select count(*)::int from public.interview_items
                         where interview_id = i.id)) as g)) then
    raise exception 'positions are not 1..n';
  end if;

  -- The existing starters keep their place in newest-first lists.
  if (select max(created_at) from public.interviews where owner_id is null and rubric_id = v_rubric)
     >= (select created_at from public.interviews where owner_id is null and title = 'General interview')
  then
    raise exception 'residency interviews must sort after "General interview" (newest first)';
  end if;
end
$$;

-- What a new signed-in user sees (RLS: starters are shared, read-only).
set role authenticated;
select set_config('request.jwt.claim.sub', '44444444-4444-4444-4444-444444444444', false) as new_user;
select 'new user sees starter interviews' as t, count(*) from public.interviews where owner_id is null;   -- 9
select 'new user sees starter questions' as t, count(*) from public.questions where owner_id is null;     -- 48
select 'new user sees starter rubrics' as t, count(*) from public.rubrics where owner_id is null;         -- 2
reset role;

-- The residency starters, newest first as the API lists them.
select i.title, split_part(i.interviewer_persona, ',', 1) as persona_name, i.tags,
       (select count(*) from public.interview_items it where it.interview_id = i.id) as questions
from public.interviews i
where i.owner_id is null
order by i.created_at desc;
