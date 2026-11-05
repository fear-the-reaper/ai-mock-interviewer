#!/usr/bin/env bash
# Apply every migration to a throwaway local Postgres (no network, no Supabase project): Supabase
# stand-ins, 0001 and 0002, seed data shaped like the project, then 0003 in one transaction, 0004
# twice (idempotent), legacy sessions and 0005 twice, 0006, 0007 and 0008 twice each (the second run must
# change nothing) and their checks, then the RLS / constraint / cascade checks. Needs the PostgreSQL server
# binaries (initdb, pg_ctl).
# Usage: backend/scripts/check_migrations.sh   (prints the checks; exit 1 if a migration fails)
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
bin="$(ls -d /usr/lib/postgresql/*/bin 2>/dev/null | sort -V | tail -1)"
[ -x "$bin/initdb" ] || { echo "PostgreSQL server binaries not found (initdb)"; exit 1; }
work="$(mktemp -d)"; port="${PGPORT_CHECK:-$(shuf -i 54000-54999 -n 1)}"
trap '"$bin/pg_ctl" -D "$work/data" -m immediate stop >/dev/null 2>&1 || true; rm -rf "$work"' EXIT
"$bin/initdb" -D "$work/data" -U postgres -A trust >/dev/null
"$bin/pg_ctl" -D "$work/data" -o "-c unix_socket_directories='' -c listen_addresses=127.0.0.1 -p $port" \
  -l "$work/log" start >/dev/null
for _ in $(seq 20); do psql -h 127.0.0.1 -p $port -U postgres -c 'select 1' >/dev/null 2>&1 && break; sleep 0.5; done
run() { psql -h 127.0.0.1 -p $port -U postgres -d t -q -v ON_ERROR_STOP=1 "$@"; }
psql -h 127.0.0.1 -p $port -U postgres -q -c "create database t"
run -f "$here/supabase/tests/00_supabase_stubs.sql"
run -f "$here/supabase/migrations/0001_init.sql" 2>/dev/null
run -f "$here/supabase/migrations/0002_shared_starters.sql" 2>/dev/null
run -f "$here/supabase/tests/10_seed_v2.sql"
run -1 -f "$here/supabase/migrations/0003_interview_builder.sql" >/dev/null
run -1 -f "$here/supabase/migrations/0004_merge_select_policies.sql" >/dev/null 2>&1
run -1 -f "$here/supabase/migrations/0004_merge_select_policies.sql" >/dev/null 2>&1  # idempotent
run -f "$here/supabase/tests/15_seed_legacy_v3.sql"
run -1 -f "$here/supabase/migrations/0005_link_legacy_sessions.sql" >/dev/null
run -1 -f "$here/supabase/migrations/0005_link_legacy_sessions.sql" >/dev/null  # idempotent
echo "0001-0005 applied (0004 and 0005 twice) on $("$bin/postgres" --version)"
echo "0005: legacy sessions after linking (expected: the two u1 'E2E general' sessions -> u1's own"
echo "interview 2, 'General interview' -> starter 1, 'Staged' -> u2's own 3; 'Twin' and the unknown title stay null)"
psql -h 127.0.0.1 -p $port -U postgres -d t -c "select id, interview_snapshot->>'title' as title, interview_id from public.sessions order by id"
psql -h 127.0.0.1 -p $port -U postgres -d t -c "select tablename, count(*) as select_policies from pg_policies where schemaname = 'public' and cmd = 'SELECT' and tablename in ('questions', 'interviews', 'rubrics') group by tablename order by tablename"
psql -h 127.0.0.1 -p $port -U postgres -d t -c "select i.id, coalesce(i.owner_id::text,'STARTER') as owner, i.title, cardinality(array(select question_id from public.interview_items where interview_id = i.id)) as questions from public.interviews i order by i.id"
# AMI-46: 0006 twice; the row counts after the second run must equal those after the first.
counts() {
  psql -h 127.0.0.1 -p $port -U postgres -d t -At -c "select (select count(*) from public.rubrics) || ' rubrics, ' || (select count(*) from public.questions) || ' questions, ' || (select count(*) from public.interviews) || ' interviews, ' || (select count(*) from public.interview_items) || ' items'"
}
before="$(counts)"
run -1 -f "$here/supabase/migrations/0006_residency_starters.sql" >/dev/null
first="$(counts)"
run -1 -f "$here/supabase/migrations/0006_residency_starters.sql" >/dev/null  # idempotent
second="$(counts)"
echo "0006: before: $before; after the first run: $first; after the second: $second"
[ "$first" = "$second" ] || { echo "0006 is not idempotent"; exit 1; }
run -f "$here/supabase/tests/30_checks_0006.sql"
# AMI-62: 0007 twice, the same way.
before="$(counts)"
run -1 -f "$here/supabase/migrations/0007_img_question_bank.sql" >/dev/null
first="$(counts)"
run -1 -f "$here/supabase/migrations/0007_img_question_bank.sql" >/dev/null  # idempotent
second="$(counts)"
echo "0007: before: $before; after the first run: $first; after the second: $second"
[ "$first" = "$second" ] || { echo "0007 is not idempotent"; exit 1; }
run -f "$here/supabase/tests/40_checks_0007.sql"
# AMI-64: 0008 twice; it also appends tags, so the signature adds the tag totals and ask_questions.
counts8() {
  psql -h 127.0.0.1 -p $port -U postgres -d t -At -c "select '$(counts)' || ', ' || (select sum(cardinality(tags)) from public.questions) || ' question tags, ' || (select sum(cardinality(tags)) from public.interviews) || ' interview tags, ' || (select count(*) from public.ask_questions) || ' ask_questions'"
}
before="$(counts)"
run -1 -f "$here/supabase/migrations/0008_interview_types.sql" >/dev/null
first="$(counts8)"
run -1 -f "$here/supabase/migrations/0008_interview_types.sql" >/dev/null  # idempotent
second="$(counts8)"
echo "0008: before: $before; after the first run: $first; after the second: $second"
[ "$first" = "$second" ] || { echo "0008 is not idempotent"; exit 1; }
run -f "$here/supabase/tests/50_checks_0008.sql"
psql -h 127.0.0.1 -p $port -U postgres -d t -f "$here/supabase/tests/20_checks_v3.sql" 2>&1 \
  | grep -v '^$' | sed 's/^psql:[^:]*:[0-9]*: //'
