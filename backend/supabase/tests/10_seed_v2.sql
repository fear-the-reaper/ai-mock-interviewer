-- Data shaped like the project before 0003: an old-format bank, a bank with an intro, a user
-- with no rubric, too many and too long key points, sessions with questions and a report.
insert into auth.users values ('11111111-1111-1111-1111-111111111111'), ('22222222-2222-2222-2222-222222222222'), ('33333333-3333-3333-3333-333333333333');
insert into public.rubrics (id, owner_id, data, created_at) values
 ('aaaaaaaa-0000-0000-0000-000000000001', '11111111-1111-1111-1111-111111111111', '{"title":"old r1","criteria":[]}', now() - interval '3 days'),
 ('aaaaaaaa-0000-0000-0000-000000000002', '11111111-1111-1111-1111-111111111111', '{"title":"new r1","criteria":[]}', now() - interval '1 day'),
 ('aaaaaaaa-0000-0000-0000-000000000003', '22222222-2222-2222-2222-222222222222', '{"title":"r2","criteria":[]}', now());
insert into public.question_banks (owner_id, data, created_at) values
 ('11111111-1111-1111-1111-111111111111', '{"title":"E2E general","greeting":"Hi.","closing":"Bye.","questions":[{"id":"q1","text":"Tell me about yourself.","key_points":["role"]},{"id":"q2","text":"Why this job?","key_points":[]}]}', now() - interval '2 days'),
 ('22222222-2222-2222-2222-222222222222', '{"title":"Staged","intro":{"opening":"Hi","question":"About you?"},"closing":"Bye.","questions":[{"id":"a","text":"  Design a cache.  ","key_points":["k1","k2","k3","k4","k5","k6","k7","k8","k9","k10"," ",""]},{"id":"b","text":"Second?"}]}', now()),
 ('33333333-3333-3333-3333-333333333333', ('{"title":"","greeting":"Hi.","closing":"Bye.","questions":[{"id":"x","text":"Q with long kp","key_points":["' || repeat('y', 250) || '"]}]}')::jsonb, now());
insert into public.interviews (id, user_id, bank_snapshot, rubric_snapshot, status, ended_at) values
 ('bbbbbbbb-0000-0000-0000-000000000001', '11111111-1111-1111-1111-111111111111', '{"title":"E2E general","questions":[]}', '{"title":"r","criteria":[]}', 'COMPLETE', now()),
 ('bbbbbbbb-0000-0000-0000-000000000002', '11111111-1111-1111-1111-111111111111', '{"title":"E2E general","questions":[]}', '{"title":"r","criteria":[]}', 'ABORTED', now());
insert into public.interview_questions (interview_id, position, question_id, asked_text, status) values
 ('bbbbbbbb-0000-0000-0000-000000000001', 1, 'q1', 'Tell me about yourself.', 'no_answer');
insert into public.reports (interview_id, overall_score, criteria, analysis, prompt_version) values
 ('bbbbbbbb-0000-0000-0000-000000000001', 2.5, '{"depth":2.5}', '{"summary":"s"}', 'analyze-v2.1');
