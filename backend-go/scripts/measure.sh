#!/usr/bin/env bash
# AMI-60: one level of QA's load harness (tests/load/client.py, unchanged) against a fresh server,
# Python (tests/load/server.py) or Go (backend-go/bin/loadserver), with the server's CPU time
# (utime + stime, all threads) read from /proc/<pid>/stat before and after the level.
#
#   measure.sh <label> <py|go> <out-dir> <hold-s> <sessions> [extra server command prefix...]
#
# Appends one line to <out-dir>/cpu.txt:
#   <label> impl=<py|go> sessions=<n> cpu_s=<s> wall_s=<s> cpu_s_per_interview_min=<x>
# The client's level JSON goes to <out-dir>/<label>/client (shared by the levels of one label, so
# N>1 is judged against that label's N=1 latency baseline). No Gemini call: both servers run the
# fake Live and refuse ALLOW_REAL_MODEL_CALLS.
set -euo pipefail
label=$1; impl=$2; out=$3; hold=$4; n=$5; shift 5
R=$(cd "$(dirname "$0")/../.." && pwd)
PY="$R/backend/.venv/bin/python"
VOICE="$R/calibration/clips/challenge-strong.wav"
mkdir -p "$out/$label"
srv_out="$out/$label/server-N$n"
rm -rf "$srv_out"; mkdir -p "$srv_out"

for _ in $(seq 60); do  # the previous server must have released its ports
  ss -ltn 2>/dev/null | grep -qE '127\.0\.0\.1:800[12]\b' || break; sleep 1
done
case "$impl" in
  py) cmd=("$PY" "$R/tests/load/server.py" --out "$srv_out" --voice "$VOICE") ;;
  go) cmd=("$R/backend-go/bin/loadserver" --out "$srv_out" --voice "$VOICE") ;;
  *) echo "impl must be py or go" >&2; exit 2 ;;
esac
(cd "$srv_out" && exec env -u ALLOW_REAL_MODEL_CALLS "$@" "${cmd[@]}") > "$srv_out/server.log" 2>&1 &
SERVER=$!
cleanup() {
  kill -TERM "$SERVER" 2>/dev/null || true
  for _ in $(seq 30); do kill -0 "$SERVER" 2>/dev/null || break; sleep 1; done
  kill -KILL "$SERVER" 2>/dev/null || true
  wait "$SERVER" 2>/dev/null || true
}
trap cleanup EXIT
for _ in $(seq 90); do curl -fsS http://127.0.0.1:8001/health >/dev/null 2>&1 && break; sleep 1; done
# `exec` keeps the pid: it is the server process itself.
pid=$SERVER
tck=$(getconf CLK_TCK)
cpu() { awk '{print $14+$15}' "/proc/$pid/stat"; }
sleep 5
c0=$(cpu); t0=$(date +%s.%N)
"$PY" "$R/tests/load/client.py" level --sessions "$n" --hold "$hold" --out "$out/$label/client" \
  > "$out/$label/client-N$n.txt" 2>&1 || echo "client exit $?" >> "$out/$label/client-N$n.txt"
c1=$(cpu); t1=$(date +%s.%N)
cs=$(echo "($c1-$c0)/$tck" | bc -l); ws=$(echo "$t1-$t0" | bc -l)
per=$(echo "$cs/($n*$hold/60)" | bc -l)
printf '%s impl=%s sessions=%d cpu_s=%.1f wall_s=%.0f cpu_s_per_interview_min=%.2f\n' \
  "$label" "$impl" "$n" "$cs" "$ws" "$per" | tee -a "$out/cpu.txt"
