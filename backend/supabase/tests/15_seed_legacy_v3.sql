-- After 0003/0004: legacy sessions with interview_id null for 0005 to link. u2 took the starter
-- bank's interview ("General interview"); u3's session names a title nothing matches; u2 also
-- has two own interviews titled "Twin" (ambiguous: left alone).
insert into public.interviews (owner_id, title, rubric_id) values
  ('22222222-2222-2222-2222-222222222222', 'Twin', 'ffda1b09-0631-4f76-8c14-036436fe61b0'),
  ('22222222-2222-2222-2222-222222222222', 'Twin', 'ffda1b09-0631-4f76-8c14-036436fe61b0');
insert into public.sessions (id, user_id, interview_snapshot, rubric_snapshot, status) values
  ('cccccccc-0000-0000-0000-000000000001', '22222222-2222-2222-2222-222222222222', '{"title":"General interview","questions":[]}', '{"title":"r","criteria":[]}', 'COMPLETE'),
  ('cccccccc-0000-0000-0000-000000000002', '33333333-3333-3333-3333-333333333333', '{"title":"No such interview","questions":[]}', '{"title":"r","criteria":[]}', 'ABORTED'),
  ('cccccccc-0000-0000-0000-000000000003', '22222222-2222-2222-2222-222222222222', '{"title":"Twin","questions":[]}', '{"title":"r","criteria":[]}', 'ABORTED'),
  ('cccccccc-0000-0000-0000-000000000004', '22222222-2222-2222-2222-222222222222', '{"title":"Staged","questions":[]}', '{"title":"r","criteria":[]}', 'ABORTED');
