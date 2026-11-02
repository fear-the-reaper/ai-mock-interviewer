# Load test results: the e2-micro backend with Gemini faked (AMI-57)

**Run:** 2026-11-01, 22:24–22:39 UTC, on `ami-backend`.
- The VM is an e2-micro in us-central1-a: 2 shared vCPUs, 969 MB RAM, 2 GB swap.
- The test container ran the production image `sha256:4ad2c60c80f1`, built from commit
  `e555671`, with `--memory 800m` and host networking.
- The client ran on the owner's machine under WSL and reached the VM over the internet. The
  signalling went through an SSH tunnel; the WebRTC media went over UDP directly.
- Gemini was faked (`fake_live.py` and `LM_FAKE=1`). No Gemini call was made.

How to run it, and what the fake does and leaves out, is in [README.md](README.md).

## Result

**The highest passing N is 1.**

**What failed first: CPU, after about two minutes of N=2.** At 22:31:50 UTC, 130 s into the
N=2 level, the e2-micro used up its CPU burst and was throttled to its sustained share. Every
latency criterion broke in the same second:
- **Event-loop lag:** p95 went from 1.3 ms to 391 ms. Every 100 ms sleep took about 250 ms
  until the level ended.
- **Interviewer audio:** it arrived late.
  - The two interviews that started before the throttle had 4.6% of their frames late.
  - The two that started after it had 32% and 45% late. The server sent 6–7 audio packets a
    second instead of 50, so neither greeting finished playing in 80–90 s.
- **Interviewer latency:** p95 went from 3.5 s (the N=1 baseline) to 8.3 s, and the worst
  reply took 8.6 s.

Nothing else broke:
- No interview hit an ICE failure or an unexpected close. All four ended cleanly: 2 complete,
  and 2 ended by the harness at the end of the hold.
- Memory was never the limit: RSS peaked at 160 MB, against the 800 MB limit, with no
  sustained swap-in.

Levels 3–6 were not run, because the run stops after the first clear failure.

## One row per level

The criteria, from the ticket:
- event-loop lag p95 ≤ 50 ms;
- gaps over 60 ms in ≤ 1% of frames in every interview;
- latency p95 within 500 ms of the N=1 baseline;
- every interview ends without an ICE failure or an unexpected close;
- RSS < 800 MB with no sustained swap-in.

| N | Interviews (complete / ended at hold) | CPU avg / max | Steal avg / max | Loop lag p50 / p95 | Gaps > 60 ms, worst interview: sent late / all | Packet loss | Latency p50 / p95 | RSS max | Swap | Failures | Result |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 2 (1 / 1) | 18% / 22% | 0.2% / 1.0% | 0.4 / 1.3 ms | 0.10% / 0.47% | 3.98% | 3336 / 3493 ms | 130 MB | 0 MB used; swap-in in 17 s, never 3 s in a row | 0 | **pass** |
| 2 | 4 (2 / 2) | 59% / 146%\* | 0.3% / 1.5% | 0.7 / 160.8 ms | 45.27% / 50.00% | 3.89% | 3677 / 8306 ms | 160 MB | 0 MB used; swap-in in 7 s, never 3 s in a row | 0 | **fail**: lag, late audio, latency |

How to read the table:
- **CPU** is the backend process, every thread included, as a share of one vCPU (100% = one
  vCPU), sampled each second.
- **Steal** is the host-wide figure from `/proc/stat`. vmstat's `st` agrees: at most 1% at N=1
  and 4% at N=2.
- **Loop lag** is the extra time a 100 ms `asyncio.sleep` took on the server.
- **Gaps:**
  - "Sent late" counts a gap with no RTP packet missing, so the server sent it late.
  - "All" adds the gaps where packets were lost on the way.
  - "Packet loss" is the share of packets lost.
  - From this machine to the VM, about 4% of packets are lost even with one interview, so the
    "all" column measures the network as much as the VM. The level is judged on "sent late";
    both are shown.
- **Latency** runs from the end of the candidate's speech to the first interviewer audio. The
  fake's VAD waits 2 s of silence, as Live is configured to, so about 3.3 s is the floor from
  this machine.
- The **server metrics** cover each level's steady window, from 30 s after the last interview
  started to the end of the 300 s hold. The client metrics cover every interview in the level.
- **Jitter** (p95 / p99 of |gap − 20 ms|) was 12.0 / 25.4 ms at N=1 and 144.3 / 748.6 ms at
  N=2.
- \* After the throttle, the CPU counters are not trustworthy (see below), so the N=2 CPU
  figures overstate the real use.

**N=2, before and after the throttle (22:31:50 UTC):**

| Window | Backend CPU (one vCPU = 100%) | VM busy (vmstat, both vCPUs = 100%) | Loop lag p50 / p95 / max | Interrupts/s |
|---|---|---|---|---|
| 22:29:40–22:31:49 (130 s) | 34–36% | 24% | 0.3 / 1.3 / 8 ms | 1,984 |
| 22:31:50–22:34:35 | 101–120% (counters inflated) | 41% | 150 / 391 / 1,158 ms | 771 |

## Steal time does not show the throttle

At no point did steal time rise: it stayed at most 1.5% in the probe and 4% in vmstat. The
throttle showed up in other ways:
- **The counters contradict each other.** The container's cgroup reported 120% of a vCPU on
  average and 275% at peak, which is more than the two vCPUs can give. At the same time,
  vmstat reported 59% idle and a run queue of 4. `docker stats` showed 308% on average and
  1467% at peak.
- **The work rate fell.** Interrupts per second dropped from about 1,980 to about 770.
  Outbound audio fell to about a sixth of real time.

**Confirmation, after production was restored (22:50–22:54 UTC).** One niced Python thread ran
a fixed busy loop for 240 s, with production up and idle; `vm_run.sh check` had shown no
interview in progress.
- For the first 30 s it ran at 10.7 M iterations a second.
- For the rest it ran at 1.17 M/s, 11% of the burst rate. The e2-micro's sustained share is
  12.5% of each vCPU, 0.25 vCPU in all.
- vmstat showed `us` up to 97% and `st` at most 3% throughout.

The e2-micro's burst lasts tens of seconds. It allowed 30 s of one full vCPU after about 11
idle minutes, and about 130 s of N=2's demand of 0.48 vCPU against its 0.25 vCPU sustained
share. Once the burst is gone, the guest gets its fractional share, and the hypervisor's taking
of the rest is not reported as steal.

## What an interview costs

| | Idle | 1 interview | 2 interviews (before the throttle) |
|---|---|---|---|
| Backend process CPU (one vCPU = 100%) | 1–2% | 18% | 34–36% |
| Whole VM, vmstat busy, in vCPUs | about 0.03 | 0.29 | 0.48 |
| Backend RSS | 108 MB | 130 MB | 140–160 MB |

- **The backend's CPU is linear:** about 0.18 vCPU per interview.
- **The VM adds about 0.1 vCPU on top.** That is the kernel's UDP and SRTP networking, Docker,
  and this run's SSH tunnel and sampler.
- **Against the e2-micro's 0.25 vCPU sustained:**
  - One interview, at 0.29 vCPU at the VM level, sits just above the line. It passed its five
    minutes, but drains the burst slowly. A long interview, or several back to back, could hit
    the throttle too.
  - Two interviews are twice the sustained share. They run well for as long as the burst lasts,
    then fail.
- **Memory is about 25 MB per interview.** It is far from any limit.

These are lower bounds on the real cost, because of what the fake leaves out (next section).

## What the fake leaves out

Real interviews cost more than these numbers, so the real capacity is at most what was
measured.
- **TLS to Vertex.** Live's websocket is TLS-encrypted, framed and masked. The fake keeps the
  SDK's JSON, base64 and pydantic work, but has no socket and no TLS.
- **Live's real burst pacing.** The fake streams evenly, in 160 ms chunks at 1.07× real time,
  the median of 333 recorded turns. Live sometimes sends a turn's first second faster, and the
  ticket assumed 40 ms chunks at 1.5×. `LOAD_CHUNK_MS=40 LOAD_SPEED=1.5` reproduces the
  ticket's figures and sends 5.6 times the messages.
- **The network wait on Flash calls.** The fake LM answers in about 1 ms, where real Check/Flow
  take 1–3 s; that adds latency, not CPU. The CPU of the real calls is missing too:
  - HTTPS and JSON;
  - the base64 of each answer's audio for grading, about 1 MB per question;
  - the final analysis.
- **Interviewer lines.** They are floored at 5 s, the recorded median turn, because the fake LM's
  lines have five words. The recorded real feedback line ran 27 s.

## Where the fake does not drive the real LiveBridge faithfully

The per-message work (the SDK's parsing, the output gate, the transcript gate's checks, the
DEBUG logging) runs on the production path. These branches are not exercised:

- **Transcript gate.** The fake always sends the first `output_transcription` before the first
  audio chunk, and its text is exactly the `say` line.
  - So every turn is confirmed at once: hold 0 ms, `gate=line`, fidelity 1.00. Live does this
    in 342 of 344 recorded turns.
  - These paths never run: the 300 ms hold timeout (the "unchecked" path), placeholders such as
    `<no speech detected>` being dropped, late transcripts, a second rendering of the line, and
    a leading "Thank you." before the line.
- **Turn order.** The fake never does what Live sometimes does (AMI-29, BUGS.md #8 and #11):
  - speak an acknowledgement before calling `next_line`;
  - call `next_line` twice, or speak off-script;
  - miss the line.
  - So the bridge's acknowledgement-turn, carried-approval, missed-line and re-prompt branches
    never ran: the run had 0 off-script turns, 0 gated drops and 0 re-prompts in every summary.
- **Interruptions.** The fake sends `interrupted` with no `turn_complete` after it. The client
  never interrupts, so the path never ran.
- **Input transcription.** It arrives as one chunk at the end of each utterance. Live sometimes
  also sends partial chunks during an answer.
- **The VAD.** The fake uses an energy threshold with Live's 2 s silence; Live's VAD is a model.
- **Connections.** There are no reconnects, no `go_away` and no session-resumption reconnect.

## Local smoke test (before the VM)

The local runs used this machine's 16 cores and a server on 127.0.0.1:8001.

**1 session:** the interview completed with 5 answers. Latency p95 was 3.0 s, with no audio gaps.
The backend used 10% of a core.

**3 sessions:** three runs.
- **Two runs were clean:** lag p95 1 ms, max 15 ms, no gaps, about 28% of a core.
- **The first run had three loop stalls** in one minute: 297 ms, 1.5 s and 673 ms. Its gaps
  peaked at 0.6% and one latency was 6.8 s.
  - The stalls did not come back in the two later runs. The stall watchdog and garbage
    collector timing were added for those two runs and found neither stalls nor long
    collections.
  - Most likely the WSL host was busy, but that is not proven.

**One end-to-end interview on the VM:** it ran over the internet on spare ports before the
downtime, with production still up. It completed, and showed the same ~4% packet loss.

## Production downtime

| | UTC |
|---|---|
| Checked: no interview log written in the last 5 min, no `/ws/call` in the last 2 h | 2026-11-01 22:22:53 |
| Production `backend` stopped (Caddy stayed up) | **2026-11-01 22:22:54** |
| Test server up on 127.0.0.1:8001 | 22:23:05 |
| N=1, 300 s hold | 22:24:06–22:29:06 |
| N=2, 300 s hold (throttled from 22:31:50) | 22:29:35–22:34:35 |
| `docker compose up -d backend` | 22:39:15 |
| **Production restored and verified**: container healthy, `GET https://ai-mock-interview-3he.pages.dev/api/rtc/config` → 401 | **22:39:30** |

**Downtime: 16 min 36 s.**
- The 401 was checked again from this machine right after the restore, and from the VM at about
  22:56.
- `~/loadtest-out/` has been removed from the VM, and no test container is left. The harness
  stays in `~/loadtest/`.
- One fault in the harness, found during the run and fixed in `sampler.sh`: its TERM trap
  didn't exit, so its loop outlived the restore by about 5 minutes, until it was killed. It only
  read cgroup files.

The raw data (probe lines, sampler logs, interview summaries) is not committed. Re-run with
README.md to regenerate it.

## CPU per interview (AMI-59, Backend, 2026-11-02)

**Result: −13% backend CPU per interview-minute at N=3 and about −10% at N=1, with no behaviour
change. The 40% goal can't be reached without one, so the work stopped there, as the ticket asks.
What is left, and what each option would change, is listed below.**

### Method

- **Harness:** this one, run unchanged, on this machine (16 cores, WSL), with the server on
  127.0.0.1:8001. Each level holds for 300 s.
- **Metric:** the backend process's CPU time from `/proc/<pid>/stat` (user + sys, all threads),
  read before and after each `client.py level`, divided by sessions × 5 minutes.
- **Profiles:** `uvx py-spy record --gil --threads --rate 100` while the server ran at N=3 for 150 s.
  - `--gil` keeps only the samples where a thread holds the GIL, so idle thread-pool workers and
    the event loop's `epoll` wait don't count.
  - `--native` was tried first and was unusable: the interpreter has no symbols, and idle threads
    were counted as busy.
  - The flame graphs and the stacks are kept locally in the git-ignored `backend/logs/ami59/`
    (`flame-before.svg`, `flame-after.svg`, `stacks-*.txt`).
- **The host drifts, so before and after runs are interleaved (B A A B).**
  - CPU time per unit of work moved by up to 30% across runs taken hours apart. The same unchanged
    code measured 6.7–8.0 before a WSL restart, and 3.9–5.9 in the hours after it.
  - So the runs that count are interleaved, one fresh server each. "Before" is the unchanged code,
    run from a copy through the harness's own `LOAD_BACKEND_DIR`. "After" is the working tree.

### Before and after: CPU seconds per interview-minute

| Level | Before (unchanged code) | After (A + B) | Change |
|---|---|---|---|
| N=3, interleaved B A A B | 3.93, 4.05 (mean 3.99) | 3.47, 3.45 (mean 3.46) | **−13%** |
| N=1, interleaved B A A B | 5.04, 5.85 (mean 5.45) | 4.89, 4.92 (mean 4.91) | **−10%** (−3% against the adjacent pair; N=1 is noisy) |

Runs that were not interleaved, kept for the record; drift makes them unreliable:

| | N=1 | N=3 |
|---|---|---|
| Before, first session (before the WSL restart) | 7.69, 7.99 | 6.73, 7.03 |
| Before, after the restart | 4.90, 5.83 | 5.29, 4.87 |
| A alone | | 4.77 |
| After (A + B) | 5.50, 5.38 | 4.07, 4.17 |

**Same behaviour.**
- Every run, before and after, completed the same interviews with the same number of answers
  (22 at N=3, 8 at N=1).
- Interviewer latency p50 was 2,921–2,922 ms both ways. p95 was 3.04–3.25 s both ways.
- Late gaps were 0–0.02%, loop lag p95 was 1 ms, and there were no failures.

**The saving is larger at N=3 than at N=1.** Every log record passes the filter of every open
interview's file handler. So the per-frame records removed here cost more per interview when
several interviews run at once.

### Top 15 functions by self time

Shares are of the GIL-holding samples in the **before** profile (6,710 samples), so the two
columns compare directly. The after profile has 4,906 samples in the same window: **−27% of
Python CPU**.

| Before | After | Function |
|---|---|---|
| 6.9% | 0.2% | `LogRecord.__init__` (logging) |
| 5.6% | 5.4% | `pump_mic` (app/rtc.py): the resampler and the bytes copy of each inbound frame |
| 4.9% | 5.0% | `asyncio.run` (the uvloop loop itself) |
| 3.5% | 4.9% | `send_data` (aioice): one UDP send per RTP packet |
| 2.3% | 2.4% | `compute_audio_level_dbov` (aiortc): a Python loop over every outbound sample |
| 2.3% | 1.2% | `<genexpr>` in `pcm16_rms` (app/call.py) |
| 2.3% | 0.2% | `Formatter.formatTime` (logging) |
| 2.0% | 2.2% | `threading.Condition.notify` (aiortc's thread hand-offs for Opus) |
| 1.9% | 0.1% | `Filterer.filter` (logging) |
| 1.8% | 1.8% | `pylibsrtp.__process` (SRTP) |
| 1.7% | 1.5% | `LiveOutTrack.recv` (app/rtc.py) |
| 1.6% | 0.1% | `Logger.callHandlers` (logging) |
| 1.6% | 1.1% | `_check_field_type_mismatches` (google-genai, per mic chunk) |
| 1.5% | 1.1% | `BaseModel.__iter__` (pydantic, per mic chunk) |
| 1.4% | 0.0% | `Logger.findCaller` (logging) |

The top of the after profile, in its own shares:

| Share | Function |
|---|---|
| 7.3% | `pump_mic` |
| 6.8% | uvloop `run` |
| 6.7% | aioice `send_data` |
| 3.3% | `compute_audio_level_dbov` |
| 3.0% | `notify` |
| 2.6% | Opus `encode` |
| 2.4% | SRTP |
| 2.1% | `LiveOutTrack.recv` |
| 2.1% | aiortc `_run_rtp` |
| 1.8% | executor `submit` |
| 1.8% | pydantic `__init__` |
| 1.7% | `pcm16_rms` |
| 1.6% | the bridge's `_pump_mic` |
| 1.6% | genai `get_value_by_path` |
| 1.5% | pydantic `__iter__` |

Logging fell from 26.5% to 2.2% of the samples.

### The changes, and what each saved

| Change | Python CPU removed (profile) | Share of the −13% |
|---|---|---|
| **A: third-party loggers at INFO** unless `LOG_LEVEL=DEBUG` (`app/log.py`). The root was at DEBUG so per-interview files keep our DEBUG lines. aiortc builds a DEBUG record for every RTP packet each way, and the websockets client one for every frame, whenever DEBUG is enabled. Every handler dropped them: stderr shows INFO, and the files keep DEBUG from `app.*` only. Now they aren't built. | 9.9 points (aiortc 6.5, websockets 3.4) | about 5 points. A alone measured −10% before interleaving, which drift exaggerates. |
| **B: per-20 ms DEBUG lines folded into the existing per-second INFO lines** (`app/call.py`, `app/rtc.py`, `app/live/session.py`, `app/routes/_session.py`). The chunk's RMS is now computed once, not twice. | 15.8 points (lines) + 1.1 (RMS) | about 8 points |

### Every changed log line

**Removed per-frame lines (each also wrote a line to the interview file):**
- `[rtc  ] interview=<id> mic frame <n> bytes state=<s>` (DEBUG, one per 20 ms inbound frame).
- `[ws   ] interview=<id> mic frame <n> bytes state=<s>` (DEBUG, the same line for the WebSocket
  audio transport).
- Both are replaced by the existing once-a-second INFO line, which keeps what they carried.

  Before:
  ```
  [ws   ] interview=<id> got the audio from FE: 50 frames, 32000 bytes state=<s>
  ```
  After, with the frame-size range and every state seen in that second:
  ```
  [ws   ] interview=<id> got the audio from FE: 51 frames, 32608 bytes (608-640 per frame) state=listening→saying
  ```
- `[live ] process user audio chunk: <n> bytes → Live (buffer=<b>s state=<s> rms=<r>)` (DEBUG, one
  per 20 ms chunk). It is replaced by the existing once-a-second INFO line.

  Before:
  ```
  [live ] process user audio: 1.0s → Live, buffer=<b>s state=<s>
  ```
  After, with the chunk count and the second's mean and peak level:
  ```
  [live ] process user audio: 1.0s → Live (50 chunks), buffer=<b>s state=<s> rms mean=<m> max=<x>
  ```

**Third-party DEBUG records:** aiortc's `RTCRtpSender(audio) > RtpPacket…` and
`RTCRtpReceiver(audio) < …`, aioice, websockets frames, httpx and google-auth. They are no longer
created unless `LOG_LEVEL=DEBUG`. They never appeared in any output before, so nothing visible
changes. With `LOG_LEVEL=DEBUG` they reach stderr as before.

No existing test asserted on these lines. `backend/tests/test_cpu_paths.py` pins the new lines,
the logger levels and the unchanged RMS values.

### Why 40% isn't reachable without a behaviour change

After the cuts, logging is 2% of the Python CPU. What remains is the audio path's fixed work per
20 ms frame, in libraries:
- **aiortc's RTP path** (sender about 25%, receiver about 14% of the after samples). It
  packetizes in Python, does SRTP, sends a UDP datagram per packet, computes the audio level, and
  hands Opus to a thread.
- **google-genai's per-chunk conversion** of each 20 ms mic chunk sent to Live (about 14%).
- **The resampler, the queues and the loop itself.**

The Opus coding and the kernel's UDP work don't hold the GIL, but still count in the /proc time.
That is why −27% of Python CPU is −13% of process CPU.

What a bigger cut would take, each needing the owner's decision:

| Option | Rough saving | What changes |
|---|---|---|
| Send mic audio to Live in 100 ms chunks instead of 20 ms | most of the genai share, about 10% | Live gets the audio up to 80 ms later, which moves end-of-speech and transcript timing |
| Stop sending outbound frames while Maya is silent (Opus DTX or pausing the track) | a large part of the sender's share, since Maya is silent for most of a call | the RTP stream and the server-side `playback_done` timing change; the browser's jitter buffer sees gaps |
| Drop aiortc's audio-level header extension, or replace `compute_audio_level_dbov` with an exact faster version (`math.sumprod`, same values) | about 2% | dropping it changes the RTP packets; the exact replacement changes nothing, but patches a library |
| `pcm16_rms` with `math.sumprod`: exact, same values | about 1% | nothing (left out: too small to measure here) |
| Run interviews in several processes (one event loop per core, with sticky routing by session) | none per interview | removes the one-core ceiling on a bigger VM, which matters more for 4 interviews than any cut above |
