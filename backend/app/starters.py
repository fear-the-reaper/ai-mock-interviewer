"""AMI-34: ids of the starter bank and rubric that supabase/migrations/0002_shared_starters.sql
inserts with `owner_id is null` (shared with every signed-in user). AMI-37's 0003 turns that bank
into four starter questions and the starter interview "General interview" (identity ids) and
drops the banks table; the rubric keeps its id."""

STARTER_BANK_ID = "1535b66f-1066-4e6c-9cd4-082387b2cd72"
STARTER_RUBRIC_ID = "ffda1b09-0631-4f76-8c14-036436fe61b0"
MIGRATION = "supabase/migrations/0002_shared_starters.sql"
