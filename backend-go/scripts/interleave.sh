#!/usr/bin/env bash
# AMI-60: the interleaved comparison. The host's speed drifts up to 30% over hours
# (tests/load/RESULTS.md, AMI-59), so the Go runs sit between two Python runs:
#   Python before (N=1, 3) → Go (N=1, 3, 6, 10) → Go again (N=1, 3, 6, 10) → Python after (N=1, 3)
# Fresh server and <hold> seconds per level. Results: <out>/cpu.txt and <out>/<label>/client.
#   interleave.sh <out-dir> [hold-s]
set -euo pipefail
out=$1; hold=${2:-300}
here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$out"
step() { echo "$(date '+%F %T') $*" | tee -a "$out/progress.txt"; }
run() { step "start $*"; "$here/measure.sh" "$@"; sleep 10; }
step "interleaved run, hold ${hold}s per level"
for n in 1 3; do run py-before py "$out" "$hold" "$n"; done
for n in 1 3 6 10; do run go-1 go "$out" "$hold" "$n"; done
for n in 1 3 6 10; do run go-2 go "$out" "$hold" "$n"; done
for n in 1 3; do run py-after py "$out" "$hold" "$n"; done
step "ALLDONE"
