-- Checks after 0007 (AMI-62, applied twice by check_migrations.sh): the IMG question bank and its
-- six interviews are all there, on the residency rubric, ordered after the 0006 starters, and
-- interview 4 of 0006 is unchanged. Any failed check raises (ON_ERROR_STOP), so the script exits 1.
\set ON_ERROR_STOP 1
do $$
declare
  v_rubric uuid;
  n int;
begin
  select id into v_rubric from public.rubrics
  where owner_id is null and data->>'title' = 'Residency interview';
  select count(*) into n from public.questions
  where owner_id is null and 'img' = any (tags) and 'residency' = any (tags);
  -- 197 from 0007 plus the 6 questions of 0006's IMG interview
  if n <> 203 then raise exception 'expected 203 img starter questions, found %', n; end if;
  if exists (select 1 from public.questions
             where owner_id is null and 'img' = any (tags) and cardinality(key_points) <> 3) then
    raise exception 'every img question has 3 key points';
  end if;
  select count(*) into n from public.interviews
  where owner_id is null and title like 'IMG residency: %' and rubric_id = v_rubric;
  if n <> 6 then raise exception 'expected 6 IMG residency interviews, found %', n; end if;
  if exists (select 1 from public.interviews i
             where i.owner_id is null and i.title like 'IMG residency: %'
               and ((select count(*) from public.interview_items it where it.interview_id = i.id) <> 6
                    or not ('img' = any (i.tags)) or i.interviewer_persona not like 'Dr. Anita Kapoor, %'))
  then
    raise exception 'an IMG residency interview lacks 6 questions, the img tag or the persona';
  end if;
  -- interview 4 of 0006 keeps its 6 questions
  if (select count(*) from public.interview_items it
      join public.interviews i on i.id = it.interview_id
      where i.owner_id is null and i.title = 'Residency for international medical graduates') <> 6
  then
    raise exception 'interview 4 of 0006 changed';
  end if;
  -- the 0007 starters sort after every 0006 starter (newest first)
  if (select max(created_at) from public.questions
      where owner_id is null and 'img' = any (tags)
        and question not in (select y.question from public.interview_items it
                             join public.interviews x on x.id = it.interview_id
                             join public.questions y on y.id = it.question_id
                             where x.title = 'Residency for international medical graduates'))
     >= (select min(q.created_at) from public.questions q
         join public.interview_items it on it.question_id = q.id
         join public.interviews x on x.id = it.interview_id
         where x.owner_id is null and x.rubric_id = v_rubric and x.title not like 'IMG residency: %')
  then
    raise exception '0007 questions must sort after the 0006 questions';
  end if;
end
$$;

select 'starter questions' as t, count(*) from public.questions where owner_id is null;    -- 4 + 44 + 197 = 245
select 'starter interviews' as t, count(*) from public.interviews where owner_id is null;  -- 1 + 8 + 6 = 15
select i.title, (select count(*) from public.interview_items it where it.interview_id = i.id) as questions
from public.interviews i where i.owner_id is null and i.title like 'IMG residency: %' order by i.created_at desc;
