-- AMI-44: link sessions created before interview templates (AMI-37) to the interview they were
-- taken from, so progress and the analysis can see them. 0003 kept their interview_id null
-- because a bank id was never stored on a session; the snapshot title still names the interview.
--
-- Only rows with interview_id null change, and only when exactly one interview matches, so the
-- file is idempotent and never guesses between two candidates. Nothing else is touched (the
-- snapshots, reports and statuses stay as they are).

-- 1. The caller's own interview with that title: 0003 turned each user's bank into an interview
--    with the bank's title, so a session taken from that bank belongs to it.
update public.sessions s
set interview_id = m.interview_id
from (
  select s2.id as session_id, min(i.id) as interview_id
  from public.sessions s2
  join public.interviews i
    on i.owner_id = s2.user_id and i.title = s2.interview_snapshot->>'title'
  where s2.interview_id is null
  group by s2.id
  having count(*) = 1
) m
where s.id = m.session_id and s.interview_id is null;

-- 2. Otherwise the starter interview with that title (for example "General interview").
update public.sessions s
set interview_id = m.interview_id
from (
  select s2.id as session_id, min(i.id) as interview_id
  from public.sessions s2
  join public.interviews i
    on i.owner_id is null and i.title = s2.interview_snapshot->>'title'
  where s2.interview_id is null
  group by s2.id
  having count(*) = 1
) m
where s.id = m.session_id and s.interview_id is null;
