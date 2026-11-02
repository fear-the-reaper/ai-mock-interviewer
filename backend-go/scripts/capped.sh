#!/usr/bin/env bash
# AMI-60: the e2-micro estimate. One level of QA's harness against a fresh Go load server that
# runs like an e2-micro's sustained share: 2 CPUs (taskset, GOMAXPROCS=2) and 0.25 CPU in total,
# with the bandwidth semantics of `docker run --cpus=0.25` (cgroup cpu.max 25ms per 100ms),
# enforced by bin/cpucap because this host has neither a working Docker engine nor a delegated
# cpu cgroup controller.
#
#   capped.sh <label> <out-dir> <hold-s> <sessions>
#
# Appends to <out-dir>/cpu.txt like measure.sh; cpucap's throttle statistics are in the server log.
set -euo pipefail
label=$1; out=$2; hold=$3; n=$4
R=$(cd "$(dirname "$0")/../.." && pwd)
PY="$R/backend/.venv/bin/python"
VOICE="$R/calibration/clips/challenge-strong.wav"
QUOTA=${CAP_QUOTA:-25ms}; CPUS=${CAP_CPUS:-0,1}
mkdir -p "$out/$label"
srv_out="$out/$label/server-N$n"
rm -rf "$srv_out"; mkdir -p "$srv_out"
for _ in $(seq 60); do
  ss -ltn 2>/dev/null | grep -qE '127\.0\.0\.1:800[12]\b' || break; sleep 1
done
(cd "$srv_out" && exec env -u ALLOW_REAL_MODEL_CALLS GOMAXPROCS=2 taskset -c "$CPUS" \
  "$R/backend-go/bin/cpucap" -quota "$QUOTA" -period 100ms -pidfile "$srv_out/server.pid" -- \
  "$R/backend-go/bin/loadserver" --out "$srv_out" --voice "$VOICE") > "$srv_out/server.log" 2>&1 &
CAP=$!
cleanup() {
  kill -TERM "$CAP" 2>/dev/null || true
  for _ in $(seq 30); do kill -0 "$CAP" 2>/dev/null || break; sleep 1; done
  kill -KILL "$CAP" 2>/dev/null || true
  wait "$CAP" 2>/dev/null || true
}
trap cleanup EXIT
for _ in $(seq 90); do curl -fsS http://127.0.0.1:8001/health >/dev/null 2>&1 && break; sleep 1; done
pid=$(cat "$srv_out/server.pid")
tck=$(getconf CLK_TCK)
cpu() { awk '{print $14+$15}' "/proc/$pid/stat"; }
sleep 5
c0=$(cpu); t0=$(date +%s.%N)
"$PY" "$R/tests/load/client.py" level --sessions "$n" --hold "$hold" --out "$out/$label/client" \
  > "$out/$label/client-N$n.txt" 2>&1 || echo "client exit $?" >> "$out/$label/client-N$n.txt"
c1=$(cpu); t1=$(date +%s.%N)
cs=$(echo "($c1-$c0)/$tck" | bc -l); ws=$(echo "$t1-$t0" | bc -l)
per=$(echo "$cs/($n*$hold/60)" | bc -l)
printf '%s impl=go-capped sessions=%d cpu_s=%.1f wall_s=%.0f cpu_s_per_interview_min=%.2f\n' \
  "$label" "$n" "$cs" "$ws" "$per" | tee -a "$out/cpu.txt"
