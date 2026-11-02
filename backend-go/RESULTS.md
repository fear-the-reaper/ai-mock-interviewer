# Go media path vs Python: load-test results (AMI-60)

**Run:** 2026-11-02/03 (23:41–00:46 PKT for the comparison) on this machine (AMD Ryzen 9 5900HX, 16 threads, WSL2 kernel 6.18), with
QA's harness `tests/load/client.py` unchanged and the servers on 127.0.0.1:8001/8002. Gemini was
faked on both sides; no Gemini call was made.

## Result

- **Go uses about 40% less CPU per interview than Python** on the same harness, interleaved:
  3.07 against 5.08 CPU-seconds per interview-minute at N=1 (−40%), and 2.35 against 4.08 at
  N=3 (−42%).
- **Go held N=6 and N=10 with nothing late:**
  - N=10 used 30–35% of one core, 1.7–2.0 CPU-seconds per interview-minute;
  - latency p95 was 2.9–3.1 s and no frame was sent late;
  - lag p95 was 1 ms and RSS 77 MB.
- **Every interview passed** at every level and in both languages: 96 interviews, no failure,
  no audio gap over 60 ms.
- **QA's client ran unchanged** against the Go server; nothing in `tests/load/` was modified.
- **The e2-micro:** Go roughly doubles what it holds, from 1 interview to about 2. That is still
  short of the owner's 4. See "The e2-micro estimate".
- **Not the same as Python, and visible to the client:** the answer comes about 5 s sooner (ICE
  ~50 ms against ~5,040 ms; aiortc waits out a STUN timeout on one interface), and latency p50
  is ~110 ms lower (2.81 s against 2.92 s).

## Method

- **The servers:**
  - **Python:** `tests/load/server.py`, the production code with only Live's connect patched
    (`tests/load/fake_live.py`).
  - **Go:** `backend-go/bin/loadserver`, the Go dev room with `internal/live/fakelive`, a
    line-for-line port of the same fake.
  - Both use the same voice clip (`calibration/clips/challenge-strong.wav`), the same fake
    timings (160 ms chunks at 1.07×, the 2 s VAD), and the same interview (intro, four questions,
    closing, spoken feedback, about 3 minutes).
  - Both charge the client side of Live what their SDK costs, per message: google-genai 2.33
    in Python, google.golang.org/genai v1.77.0 in Go. Neither has a socket or TLS to Vertex.
- **The metric:** the server's CPU time (utime + stime, all threads) from `/proc/<pid>/stat`,
  read before and after each level, divided by sessions × hold minutes. It is the AMI-59 method
  (`backend-go/scripts/measure.sh`).
- **The order:** interleaved, with a fresh server per level and 300 s per level
  (`backend-go/scripts/interleave.sh`): Python before (N=1, 3), Go (N=1, 3, 6, 10), Go again
  (N=1, 3, 6, 10), Python after (N=1, 3). AMI-59 found the host drifts up to 30% between runs
  hours apart.
- **The pass rule** is the harness's own:
  - lag p95 ≤ 50 ms;
  - gaps over 60 ms that were sent late ≤ 1% of frames in every interview;
  - latency p95 within 500 ms of the N=1 baseline;
  - no failed interview;
  - RSS < 800 MB.
- **Lag means something different in Go.** For Python it is the asyncio loop's lag. Go has no
  single loop, so the Go probe reports how late a 100 ms sleep wakes up, ten times a second: the
  delay of Go's scheduler and timers under load.

## CPU per interview-minute

The server's CPU time per interview-minute, in CPU-seconds (one core for one minute = 60):

| N | Python before | Go, round 1 | Go, round 2 | Python after | Go vs Python, means |
|---|---|---|---|---|---|
| 1 | 5.43 | 3.06 | 3.08 | 4.72 | 3.07 vs 5.08: **−40%** |
| 3 | 4.30 | 2.53 | 2.16 | 3.86 | 2.35 vs 4.08: **−42%** |
| 6 | – | 2.19 | 1.87 | – | – |
| 10 | – | 1.96 | 1.67 | – | – |

- **Against the adjacent run only:** N=1 is −44% (5.43 → 3.06) and −35% (3.08 → 4.72); N=3 is
  −41% (4.30 → 2.53) and −44% (2.16 → 3.86).
- **The host drifted during the run.** Python's N=1 went from 5.43 to 4.72 (−13%) and Go's N=3
  from 2.53 to 2.16 (−15%), the same direction, which is why the table uses means.
- **The cost per interview falls as N grows,** in both languages: fixed costs (the idle server,
  the probe, Go's scheduler wake-ups) are shared by more interviews.
- **Python wasn't run at N=6 and N=10.** At ~4 CPU-seconds per interview-minute, N=10 would ask
  for ~0.65 of a core from its one event loop. It would likely still pass on this 16-thread
  host but fail far earlier on the e2-micro (tests/load/RESULTS.md).

### Every level

Columns:
- **CPU %** is the probe's view, of one core, sampled each second over the steady window.
- **Lag:** Python's is the asyncio loop's; Go's is the 100 ms sleep's overshoot.
- **Late / all gaps:** the worst interview's share of gaps over 60 ms. "Late" means nothing was
  lost across the gap, so the server sent it late.

| Run | N | CPU s / interview-min | CPU % of a core (avg / max) | Interviews (complete/cut) | Answers | Latency p50 / p95 | Late / all gaps | Jitter p95 / p99 | Lag p50 / p95 / max | RSS max | Failures | Result |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| py-before | 1 | **5.43** | 9% / 17% | 2 (1/1) | 8 | 2930 / 3102 ms | 0.00% / 0.00% | 1.9 / 8.2 ms | 0.2 / 1.0 / 4 ms | 127 MB | 0 | pass |
| py-before | 3 | **4.30** | 23% / 33% | 6 (3/3) | 21 | 2922 / 3222 ms | 0.00% / 0.00% | 1.9 / 10.4 ms | 0.1 / 1.0 / 5 ms | 146 MB | 0 | pass |
| go-1 | 1 | **3.06** | 5% / 8% | 2 (1/1) | 8 | 2801 / 2834 ms | 0.00% / 0.00% | 0.9 / 4.8 ms | 0.6 / 1.0 / 2 ms | 40 MB | 0 | pass |
| go-1 | 3 | **2.53** | 13% / 34% | 6 (3/3) | 22 | 2810 / 2918 ms | 0.00% / 0.00% | 1.1 / 5.9 ms | 0.5 / 1.0 / 2 ms | 48 MB | 0 | pass |
| go-1 | 6 | **2.19** | 23% / 43% | 12 (6/6) | 47 | 2821 / 2975 ms | 0.00% / 0.00% | 1.0 / 6.0 ms | 0.4 / 1.0 / 3 ms | 59 MB | 0 | pass |
| go-1 | 10 | **1.96** | 35% / 48% | 20 (10/10) | 75 | 2820 / 3068 ms | 0.00% / 0.00% | 1.0 / 1.3 ms | 0.3 / 1.0 / 2 ms | 77 MB | 0 | pass |
| go-2 | 1 | **3.08** | 5% / 11% | 2 (1/1) | 8 | 2820 / 3035 ms | 0.00% / 0.00% | 0.9 / 5.0 ms | 0.5 / 1.0 / 3 ms | 39 MB | 0 | pass |
| go-2 | 3 | **2.16** | 11% / 14% | 6 (3/3) | 22 | 2821 / 3051 ms | 0.00% / 0.00% | 0.9 / 1.1 ms | 0.5 / 1.0 / 2 ms | 48 MB | 0 | pass |
| go-2 | 6 | **1.87** | 20% / 36% | 12 (6/6) | 47 | 2801 / 3013 ms | 0.00% / 0.00% | 0.9 / 1.2 ms | 0.4 / 1.0 / 1 ms | 59 MB | 0 | pass |
| go-2 | 10 | **1.67** | 30% / 38% | 20 (10/10) | 75 | 2820 / 2908 ms | 0.00% / 0.00% | 0.9 / 1.2 ms | 0.3 / 1.0 / 1 ms | 77 MB | 0 | pass |
| py-after | 1 | **4.72** | 8% / 13% | 2 (1/1) | 8 | 2920 / 3131 ms | 0.00% / 0.00% | 1.6 / 2.1 ms | 0.2 / 0.9 / 2 ms | 126 MB | 0 | pass |
| py-after | 3 | **3.86** | 20% / 30% | 6 (3/3) | 21 | 2922 / 3227 ms | 0.00% / 0.00% | 1.8 / 2.4 ms | 0.1 / 0.9 / 2 ms | 144 MB | 0 | pass |

Also seen:
- **ICE connected, p50:** Python 5,028–5,044 ms, Go 48–55 ms.
- **The client's own loop lag** stayed under 1.8 ms p95, so the clients were not the bottleneck.
- **No packet was lost** on loopback.
- **At N=10 the Go server ran 18 threads and up to 324 goroutines.** Its GC ran 93 times in the
  300 s, pausing 11.6 ms in all.
- **The answers are the same:** 8 at N=1 and 21–22 at N=3 in both languages, with interviews
  ending in the same pattern (one complete and one cut per slot).

### Where Go's CPU goes

A 60 s CPU profile of the Go server at N=3 (pprof on the probe port, `bin/loadserver`). Shares
are of the profile's samples, user and system time:

| Share | What |
|---|---|
| 40% | The outbound track (`OutTrack.run`). Opus encode alone is **18%**: a frame every 20 ms, silence included, as aiortc does. The rest is SRTP and the UDP send |
| 19% | The inbound pump (`Peer.pumpMic`): Opus decode **11%**, plus RTP read and unmarshal |
| 9% | Mic audio to the fake Live (`Bridge.pumpMic`), mostly the SDK-equivalent JSON and base64 (7%) |
| 25% | Syscalls (counted inside the rows above): UDP `sendmsg`/`recvmsg` for 100 packets a second per interview |
| 13% | The scheduler's futex wake-ups (Go waking goroutines across threads) |
| < 1% | Logging (0.6%) and GC |

So Go's cost is mostly fixed work per 20 ms frame in libopus and the kernel, which Python paid too
(its Opus is the same C library). What made Python dearer is its own Python-level packet,
resampling and SDK handling around those calls.

**Further cuts, all Go-side, none a behaviour change unless stated:**
- **Silence frames.** About two thirds of the outbound frames are silence (an N=1 interview sent 3,438 frames, 1,128 with audio); a cached silence packet could
  skip the encoder there. Only if a test shows the packets are byte-identical to what the
  encoder would produce: otherwise it changes the stream.
- **A shared 20 ms ticker** for all interviews instead of one timer per interview, which cuts
  futex wake-ups.
- **The behaviour changes AMI-59 listed still apply,** each the owner's decision: Opus DTX,
  100 ms mic chunks to Live.

## What the harness leaves out

The same caveats as the Python results (tests/load/RESULTS.md), which hold for both languages:
- no TLS or websocket framing to Vertex;
- no real Flash calls (phase 1 has no LM client);
- Live's even pacing instead of its bursts;
- loopback instead of the internet (no loss, so no recovery work).

Two things favour Go slightly:
- The Python bridge also writes a DEBUG line per Live audio chunk (`gate: turn=N forward …`,
  about 6 a second) into the interview file. Go puts those totals in the turn's line.
- The transcript gate's checks (AMI-31) don't exist in Go yet. In Python they are a small part
  of the per-message work.

**The measured build** is the code in this directory minus the changes made after the run:
- the once-a-second `[rtc] sent to the browser …` DEBUG line;
- `state` events queued under the call's lock;
- pprof on the load server's probe port;
- the golangci-lint pass: errors that were ignored are now checked (an outbound write failure is logged once), and every blocking send selects on the session's end.

Each costs nanoseconds to microseconds a second. The profile and the e2-micro runs used the build
with the first three. The final build ran QA's client again at N=3 for 200 s: 3 complete
interviews, 15 answers, no gaps, latency p95 2.96 s, 2.17 CPU-seconds per interview-minute
(inside the measured 2.16–2.53).

**Benchmarks** of the per-chunk Go work (`go test -bench`, this host):

| Benchmark | Time | Allocations |
|---|---|---|
| `RMS16` of a 20 ms mic chunk | 230 ns | 0 |
| `MicToLive` (the bridge's accounting) | 40 ns | 0 |
| `MicReceived` (the per-second mic line) | 13 ns | 0 |
| The SDK-equivalent encode of a mic chunk to Live | 9.1 µs | 38 |
| The SDK-equivalent decode of a 160 ms audio message | 126 µs | 79 |
| One interview-file log line | 1.8 µs | 4 |
| A `say` event's JSON | 1.7 µs | 21 |

Per interview, that is 50 encodes and about 6 decodes a second, under 0.1% of a core.

## The e2-micro estimate

**Estimate: the e2-micro holds 2 interviews with the Go media path, 3 at the edge, against 1 with
Python. The owner's 4 needs a bigger machine either way.**

### Why there is no Docker run

The ticket asked for `docker run --cpus=0.25`, but no Docker engine was available:
- Docker Desktop's engine never came up on this machine. Its backend logged `connect tcp
  192.168.65.7:2375: no route to host` from start-up on, and the WSL socket hung. Fixing that
  means changing the Windows host's Docker or WSL setup, which was left alone.
- Without Docker, the same limit can be set directly with a cgroup, but the cpu cgroup
  controller isn't delegated to the user (only `memory` and `pids` are), and there is no sudo.

So `backend-go/bin/cpucap` applies `cpu.max`'s rule from user space. Once the server has used
its quota of CPU in a 100 ms period, summed over all its threads (user and system, from
`/proc/<pid>/task/*/schedstat`, read every 1 ms), it is stopped (SIGSTOP) until the next period.
It overshoots by up to about 1 ms a period. A busy loop under a 25 ms quota ran 0.78 s of 3.1 s,
which is 25%.

The server ran pinned to 2 CPUs with `GOMAXPROCS=2`, like the e2-micro's 2 vCPUs, with 300 s
per level (`backend-go/scripts/capped.sh`).

### Two quotas

- **25 ms per 100 ms**: what `--cpus=0.25` sets, but of this host's cores.
- **12.5 ms per 100 ms**: adjusted for speed. AMI-57 measured the Python backend at 0.18 vCPU per
  interview on the e2-micro, and the same code costs 0.09 of a core here (5.4 CPU-seconds per
  interview-minute). So one e2-micro vCPU-second does about half this host's work, and 0.25
  e2-micro vCPU is about 0.125 of a core here.

| Quota | N | CPU s / interview-min | CPU % (avg / max) | Periods throttled | Latency p50 / p95 | Late gaps (worst) | Jitter p95 / p99 | Lag p95 / max | Result |
|---|---|---|---|---|---|---|---|---|---|
| 25 ms | 1 | 2.55 | 4% / 7% | 0% | 2802 / 3029 ms | 0.00% | 0.9 / 1.2 ms | 1.0 / 1 ms | pass |
| 25 ms | 3 | 2.37 | 12% / 20% | 3% | 2806 / 2997 ms | 0.13% | 2.9 / 19.2 ms | 1.1 / 10 ms | pass |
| 25 ms | 5 | 2.06 | 18% / 25% | 8% | 2811 / 2927 ms | 0.46% | 5.2 / 20.6 ms | 1.1 / 14 ms | pass |
| 25 ms | 7 | 1.82 | 22% / 29% | 15% | 2820 / 3071 ms | 0.40% | 2.5 / 19.9 ms | 1.1 / 37 ms | pass |
| 25 ms | 9 | 1.59 | 25% / 29% | 67% | 2820 / 2968 ms | **1.55%** | 19.8 / 48.6 ms | 1.5 / 11 ms | **fail**: late audio |
| 12.5 ms | 1 | 2.74 | 5% / 9% | 2% | 2812 / 2925 ms | 0.09% | 1.1 / 9.5 ms | 1.0 / 49 ms | pass |
| 12.5 ms | 2 | 2.38 | 8% / 12% | 7% | 2801 / 2851 ms | 0.40% | 3.4 / 19.8 ms | 1.1 / 12 ms | pass |
| 12.5 ms | 3 | 2.31 | 12% / 16% | 35% | 2821 / 3079 ms | 0.89% | 19.4 / 37.1 ms | 1.2 / 79 ms | pass, at the limit |
| 12.5 ms | 4 | 1.89 | 13% / 18% | 86% | 2812 / 2851 ms | **2.12%** | 23.4 / 48.0 ms | 1.5 / 10 ms | **fail**: late audio |

Every capped interview ended cleanly (no failure, no ICE problem); the levels that failed failed
on audio sent late.

### What goes wrong at the limit, and the estimate

Once the server sits on its quota, frames leave in bursts:
- the worst frame of a second left 85–101 ms late (the new `[rtc] sent to the browser` line);
- jitter p99 reaches 37–49 ms;
- gaps over 60 ms pass 1% of the frames.

The probe's lag stays low (p95 1.5 ms), so under cpucap it doesn't show the throttle.
- Its 100 ms sleeps lock onto cpucap's 100 ms periods: a wake-up delayed by a stop lands just
  after a resume, so the next sleep ends just after the next resume, when the process runs.
- On the VM, the loop lag did show the throttle (AMI-57).
- Here the late frames and the jitter are the signal.

From there to the e2-micro:
- **The speed-adjusted run holds 3,** but it gives the server the whole 0.25 vCPU.
- **On the VM, the cap is on the whole machine.** The kernel's UDP and SRTP work, Docker and
  Caddy share it. AMI-57 measured about 0.03 vCPU idle and about 0.1 vCPU in all beside the
  backend at N=1, though that included its SSH tunnel and sampler.
- **With 0.03–0.06 vCPU of that taken out,** about 0.2 vCPU is left for the server, which is
  about 2.5 interviews at 2.3 CPU-seconds per interview-minute here (×2 for the e2-micro).
- **So: 2 interviews reliably, 3 not reliably.** Python held 1.

This assumes the throttled state. The e2-micro's burst (tens of seconds at a full vCPU after idle
minutes) carries more for a while, as AMI-57 saw with Python.

**The owner's 4, by the same arithmetic:**
- an e2-small (2 vCPUs, 0.5 vCPU sustained) gives about 0.45 vCPU to the server, about 5
  interviews with Go and 2 with Python;
- an e2-medium (1 vCPU sustained) gives about 10 with Go.

Real Flash calls (TLS, JSON, the answer audio for grading) will add to every interview's cost
from phase 3 on. A load test on the chosen machine remains the check, as `DECISIONS.md` says.
