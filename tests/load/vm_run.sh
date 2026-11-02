#!/usr/bin/env bash
# AMI-57: the VM side of the load test. Runs on ami-backend from ~/loadtest (copied there with
# gcloud compute scp; never from the repo checkout).
#
#   vm_run.sh check     no interview in progress? (exit 1 if one may be)
#   vm_run.sh run       check, stop the production backend, run the test container until
#                       ~/loadtest-out/DONE appears (or MAX_MIN minutes pass), then restore
#   vm_run.sh restore   restore and verify production by hand
#
# `run` restores production on every exit (a trap: success, failure, a signal or the deadline):
# the test container is removed, `docker compose up -d backend` runs in ~/ai-mock-interview/deploy,
# then it waits for the container to be healthy and checks that the Pages proxy reaches it
# (GET /api/rtc/config answers 401 without a token). Caddy is never touched. Start it detached,
# so a dropped SSH session cannot stop it halfway:
#   setsid nohup bash ~/loadtest/vm_run.sh run >~/loadtest-out/vm_run.log 2>&1 </dev/null &
#
# The test container gets a minimal environment (server.py sets the rest): no
# deploy/.env.production, so no Supabase keys and no GCP project.
set -uo pipefail
LOADTEST=${LOADTEST:-$HOME/loadtest}
OUT=${OUT:-$HOME/loadtest-out}
DEPLOY=${DEPLOY:-$HOME/ai-mock-interview/deploy}
MAX_MIN=${MAX_MIN:-65}
NAME=ami-loadtest
PAGES_CHECK=https://ai-mock-interview-3he.pages.dev/api/rtc/config

log() { printf '%s %s\n' "$(date -u +%FT%TZ)" "$*"; }
prod_id() { (cd "$DEPLOY" && docker compose ps -aq backend); }

check() {
  local prod recent opened closed
  prod=$(prod_id)
  if [ -z "$prod" ]; then log "check: no production backend container"; return 1; fi
  recent=$(docker exec "$prod" find /app/logs/interviews -type f -mmin -5 2>/dev/null | wc -l)
  log "check: interview log files written in the last 5 minutes: $recent"
  opened=$(docker logs --since 2h "$prod" 2>&1 | grep -c '\[ws   \] ws/call accepted')
  closed=$(docker logs --since 2h "$prod" 2>&1 |
    grep -cE '\[ws   \] (interview=\S+ session closed status=|ws/call closing code=)')
  log "check: /ws/call in the last 2 h: $opened accepted, $closed closed"
  docker logs --since 2h "$prod" 2>&1 | grep '\[ws   \]' | grep -E 'ws/call|session closed' |
    tail -5 | cut -c1-160
  if [ "$recent" -ne 0 ] || [ "$opened" -gt "$closed" ]; then
    log "check: an interview may be in progress: not stopping production"
    return 1
  fi
  log "check: no interview in progress"
}

verify() {
  local prod health code
  prod=$(prod_id)
  for _ in $(seq 1 60); do
    health=$(docker inspect -f '{{.State.Health.Status}}' "$prod" 2>/dev/null)
    [ "$health" = healthy ] && break
    sleep 3
  done
  code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 20 "$PAGES_CHECK")
  log "verify: backend container $health; GET $PAGES_CHECK → $code (401 expected)"
  [ "$health" = healthy ] && [ "$code" = 401 ]
}

restore() {
  trap - EXIT
  set +e
  log "restore: stopping the sampler and the test container"
  [ -n "${SAMPLER:-}" ] && kill "$SAMPLER" 2>/dev/null
  if docker inspect "$NAME" >/dev/null 2>&1; then
    docker logs "$NAME" >"$OUT/server.log" 2>&1
    docker rm -f "$NAME" >/dev/null
  fi
  log "restore: docker compose up -d backend"
  (cd "$DEPLOY" && docker compose up -d backend)
  verify
  local ok=$?
  echo "downtime_end=$(date -u +%FT%TZ)" >>"$OUT/downtime.txt"
  echo "verified=$([ $ok -eq 0 ] && echo yes || echo NO)" >>"$OUT/downtime.txt"
  log "restore: done (verified=$([ $ok -eq 0 ] && echo yes || echo NO))"
}

run() {
  mkdir -p "$OUT" && chmod 777 "$OUT" # the container's user (uid 10001) writes here
  rm -f "$OUT/DONE"
  check || exit 1
  local prod img
  prod=$(prod_id)
  img=$(docker inspect -f '{{.Image}}' "$prod") # the image compose built, by ID
  trap restore EXIT
  trap 'log "signal: exiting"; exit 130' INT TERM HUP
  echo "downtime_start=$(date -u +%FT%TZ)" >"$OUT/downtime.txt"
  log "run: stopping the production backend (Caddy stays up)"
  (cd "$DEPLOY" && docker compose stop backend) || exit 1
  log "run: starting $NAME from image $img"
  docker run -d --name "$NAME" --network host --memory 800m \
    -v "$LOADTEST":/loadtest:ro -v "$OUT":/out \
    -e LOG_LEVEL=INFO \
    "$img" python /loadtest/server.py --out /out >/dev/null || exit 1
  for _ in $(seq 1 60); do
    curl -fsS -o /dev/null --max-time 2 http://127.0.0.1:8001/health && break
    sleep 1
  done
  curl -fsS -o /dev/null --max-time 2 http://127.0.0.1:8001/health || {
    log "run: test server never became healthy"
    exit 1
  }
  log "run: test server up on 127.0.0.1:8001 (probe on 8002)"
  bash "$LOADTEST/sampler.sh" "$OUT/sampler" "$NAME" &
  SAMPLER=$!
  local deadline=$(($(date +%s) + MAX_MIN * 60))
  while [ ! -f "$OUT/DONE" ]; do
    if [ "$(date +%s)" -ge "$deadline" ]; then log "run: $MAX_MIN-minute deadline reached"; break; fi
    if [ "$(docker inspect -f '{{.State.Running}}' "$NAME" 2>/dev/null)" != true ]; then
      log "run: the test container stopped"
      break
    fi
    sleep 5
  done
  log "run: finished"
}

case "${1:-}" in
check) check ;;
run) run ;;
restore) restore ;;
*)
  echo "usage: vm_run.sh check|run|restore" >&2
  exit 2
  ;;
esac
