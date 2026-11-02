#!/usr/bin/env bash
# AMI-57: VM-side sampler for the load test, one sample a second until it is killed.
#   sampler.sh OUT_DIR [CONTAINER]
# - vmstat.log: `vmstat -n -t 1` (us sy id wa st = CPU, st is the steal time; si so = swap in/out;
#   free = free memory), one line a second with a timestamp;
# - docker_stats.log: `docker stats` for the test container (one streaming process, not one per
#   second, so the sampler costs the e2-micro little), each line prefixed with the epoch second;
# - cgroup.csv: the container's cgroup v2 CPU time, memory and swap, plus MemAvailable,
#   SwapFree and the host's pswpin/pswpout counters.
set -u
OUT=${1:?usage: sampler.sh OUT_DIR [CONTAINER]}
NAME=${2:-ami-loadtest}
mkdir -p "$OUT"

vmstat -n -t 1 >"$OUT/vmstat.log" &
VM=$!
docker stats --format '{{.Name}},{{.CPUPerc}},{{.MemUsage}},{{.MemPerc}},{{.PIDs}}' "$NAME" 2>&1 |
  while IFS= read -r line; do printf '%(%s)T %s\n' -1 "$line"; done >"$OUT/docker_stats.log" &
DS=$!
cleanup() { kill "$VM" "$DS" 2>/dev/null; pkill -P $$ 2>/dev/null; }
trap cleanup EXIT
trap 'exit 0' INT TERM # exit runs the EXIT trap; a trap without exit would keep the loop going

cid=$(docker inspect -f '{{.Id}}' "$NAME")
cg=/sys/fs/cgroup/system.slice/docker-$cid.scope
[ -d "$cg" ] || cg=$(dirname "$(find /sys/fs/cgroup -maxdepth 3 -type d -name "*$cid*" | head -1)/x")
echo "ts,cpu_usage_usec,mem_current,mem_swap_current,mem_avail_kb,swap_free_kb,pswpin,pswpout" \
  >"$OUT/cgroup.csv"
while sleep 1; do
  cpu=$(awk '/^usage_usec/{print $2}' "$cg/cpu.stat" 2>/dev/null)
  mem=$(cat "$cg/memory.current" 2>/dev/null)
  swp=$(cat "$cg/memory.swap.current" 2>/dev/null)
  read -r avail sfree < <(awk '/^MemAvailable:/{a=$2} /^SwapFree:/{s=$2} END{print a, s}' /proc/meminfo)
  read -r pin pout < <(awk '/^pswpin /{i=$2} /^pswpout /{o=$2} END{print i, o}' /proc/vmstat)
  printf '%(%s)T,%s,%s,%s,%s,%s,%s,%s\n' -1 "$cpu" "$mem" "$swp" "$avail" "$sfree" "$pin" "$pout" \
    >>"$OUT/cgroup.csv"
done
