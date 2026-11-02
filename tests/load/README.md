# Load test: concurrent interviews on the backend, with Gemini faked (AMI-57)

This harness measures how many interviews one backend process handles at the same time before
audio or turn-taking degrades. It runs the real server path with only Gemini faked. The results
are in [RESULTS.md](RESULTS.md).

**No Gemini and no Gemini Live calls (CLAUDE.md rule 8).**
- Live is replaced by a scripted fake `connect`, and Flash by `LM_FAKE=1`.
- `server.py` refuses to start if `ALLOW_REAL_MODEL_CALLS` is set, and it replaces google-genai's
  `Client` with a stub that raises.
- The test server gets no Supabase keys and no GCP project: it blanks them, runs from a
  directory with no `.env`, and on the VM never sees `deploy/.env.production`.
- No file here holds a credential, and `scripts/check_secrets.sh` stays clean.

## Files

| File | Runs on | What it does |
|---|---|---|
| `server.py` | the server | Runs `app.main:app` with uvicorn and the production flags, on 127.0.0.1:8001. Only Live's connect function is patched. It also probes once a second and serves the probe lines on 127.0.0.1:8002. |
| `fake_live.py` | the server | `LoadLiveSession`, the scripted Gemini Live (see below). |
| `client.py` | this machine | N concurrent aiortc peers on `/ws/dev`, one process each. It measures each interview, judges each level and prints the results table. |
| `sampler.sh` | the VM | Once a second: `vmstat` (with `st`, the steal time), `docker stats` for the test container, and the container's cgroup memory and swap. |
| `vm_run.sh` | the VM | Checks that no interview is running, stops production and runs the test container until told to stop. It always restores production, through a trap and a deadline. |
| `stage.sh` | this machine | Builds the directory that is copied to the VM as `~/loadtest/`. It adds the fake LM and the dev room's bank and rubric, which the image doesn't contain, taken from the VM's commit, plus a voice clip. |

## What is real and what is fake

**Real: the code production runs.**
- `app/rtc.py`: aiortc, Opus both ways, the resampling, and server-side `playback_done`.
- `LiveBridge`: the output gate, the AMI-31 transcript gate, the turn log and the timings.
- `InterviewLoop` and `Brain`, on the fake LM.
- `Call`, the dev-room route, and the per-interview DEBUG log and summary files.
- The dev room's content, `samples/general-bank-v2.json` with `general-rubric.json`: an intro,
  four questions, a closing and spoken feedback. A full interview takes about 3 minutes.
- One uvicorn process on uvloop, started with the production command's flags.

**Fake: `LoadLiveSession` behaves the way Gemini Live does for the bridge.** The message order
follows `backend/tests/fakes/live.py`, `backend/tests/test_live_session.py` and the recorded
production logs.
- **Text turns** (`Begin.`, `[feedback ready]`, re-prompts, nudges): it answers each with a
  `next_line` tool call, then `turn_complete`.
- **Tool responses:**
  - A non-empty `say` is spoken in a new turn. First comes an `output_transcription` with its
    first words. Then come the audio chunks (24 kHz 16-bit PCM from a real voice clip), with the
    rest of the transcript about once a second. The turn ends with `generation_complete` and
    `turn_complete`.
  - An empty `say` gets no audio.
- **The candidate's turn:**
  - The mic audio goes through an energy VAD that uses the bridge's `VAD_SILENCE_MS` (2 s).
  - At the end of an answer it sends one `input_transcription` with about 2.6 words per second
    of speech, which is above `TRANSCRIPT_MIN_WORDS_PER_10S`. Then it sends a tool call and
    `turn_complete`.
  - Speech while the fake is speaking interrupts it.
- **Serialization cost:** google-genai 2.33's own converters do the work.
  - Each mic chunk is validated, base64-encoded and JSON-encoded as `send_realtime_input` does.
  - Each message received goes through `_receive`: JSON, the Vertex converter, pydantic and the
    base64 decode of the audio.
  - The websockets library's per-frame DEBUG records are created as well. The per-interview
    files drop them, as they do in production.

**The timings come from 333 recorded production turns** under `backend/logs/interviews/`. Each
can be overridden with an environment variable on the server (`LOAD_CHUNK_MS`, `LOAD_SPEED`,
`LOAD_MIN_LINE_S`, ...; see `FakeConfig`).

| Setting | Value | Source |
|---|---|---|
| Audio chunk | 160 ms (7680 bytes) | Live's usual message size |
| Pacing | 1.07× real time | Median of the recorded turns; p10 0.86, p90 1.10 |
| `Begin.` → tool call | 0.4 s | Recorded |
| Input transcript → tool call | 0.2 s | Recorded median 0.23 s |
| Tool response → first audio | 0.5 s | Recorded median 0.51 s |
| Interviewer line length | 3 words/s, at least 5 s | Recorded median turn 5.1 s; the fake LM's lines ("Okay. Next question: FAKE FLOW.") would otherwise last under 2 s |

The ticket asked for about 40 ms chunks at about 1.5× real time. The production logs don't show
that, so the fake uses what they show. To reproduce the ticket's figures, set
`LOAD_CHUNK_MS=40 LOAD_SPEED=1.5`. That sends 5.6 times as many messages per second of speech.

**Not simulated:**
- TLS to Vertex, and the websocket framing and masking.
- Live's real burst pacing: it sometimes sends a turn's first second faster.
- The network wait on Flash calls. The fake LM answers in about 1 ms, and real Check/Flow take 1-3 s.
- Grading and the final analysis, which cost nothing with the fake LM.

These are noted in RESULTS.md too.

## Measurements and the pass rule

**Per interview, from `client.py`:**
- WebSocket connect, ICE gathering, offer → answer and offer → ICE connected times.
- Every inbound RTP packet's arrival time and sequence number, from a patch on aiortc's
  receiver. From these it reports p95/p99 jitter (|gap − 20 ms|), losses, the largest gap,
  and the share of gaps over 60 ms, split two ways:
  - **sent late**: no packet is missing across the gap, so the server sent it late;
  - **lost**: packets are missing, so the network dropped them.
- The interviewer latency: the end of the candidate's speech to the first interviewer audio
  frame. The fake's VAD waits 2 s of silence first, so about 2.9 s is the floor (3.3 s from
  this machine to the VM).
- The end status, plus any ICE failure or unexpected close.
- The client's own event-loop lag, which shows that the client is not the bottleneck.

**On the server, once a second from `server.py`:**
- Event-loop lag: ten samples a second of a 100 ms sleep.
- Process CPU across all threads (aiortc encodes Opus in a thread pool), RSS and swap.
- Host CPU steal and swap-in/out pages. On the e2-micro, steal does not show the CPU throttle;
  the loop lag and the late audio do (RESULTS.md).
- The container's cgroup memory, and the time spent in Python's garbage collector.
- When the loop misses a 20 ms heartbeat for 250 ms, a watchdog thread writes the loop
  thread's stack to `stalls.log` every 50 ms, to show where the time goes.

**A level passes when all of these hold:**
- Event-loop lag p95 is at most 50 ms.
- Gaps over 60 ms that were **sent late** are at most 1% of the frames, in every interview.
  The ticket counts every gap. But the path from this machine to the VM loses about 4% of
  packets even with one interview, so the raw share measures the network, not the VM. Both
  shares are in the table.
- Interviewer latency p95 is within 500 ms of the 1-session baseline.
- Every interview ends with COMPLETE, or with ABORTED after the harness's own `end` at the end
  of the hold, with no ICE failure and no unexpected close.
- RSS stays under 800 MB, and swap-in never runs for 5 seconds in a row.

A level holds for `--hold` seconds (300 for the VM run). Each slot runs interviews back to back
for that long; an interview still running at the end gets `end`, as the Leave button sends.
The server metrics cover the window from 30 s after the last slot started to the end of the
hold.

## Run it locally (the smoke test)

Use the backend's venv, and free ports (8001 and 8002; check `ss -ltnp`). The calibration clips
must be present in `calibration/clips/`; they are git-ignored.

```bash
OUT=/tmp/ami-load            # any directory without a .env
env -u ALLOW_REAL_MODEL_CALLS backend/.venv/bin/python tests/load/server.py \
  --out "$OUT/server" --voice calibration/clips/challenge-strong.wav &
SERVER=$!
backend/.venv/bin/python tests/load/client.py level --sessions 1 --hold 240 --out "$OUT/client"
backend/.venv/bin/python tests/load/client.py level --sessions 3 --hold 200 --out "$OUT/client"
backend/.venv/bin/python tests/load/client.py table --out "$OUT/client"
kill $SERVER
```

The first level writes `baseline.json` (latency p95), and later levels in the same `--out` are
judged against it. Each interview's server log is in `$OUT/server/logs/interviews/`.

## Run it on the VM

Production is down from step 4 until `DONE` in step 6. Prove the harness locally first.
- Before `run` stops the backend, `vm_run.sh check` makes sure no interview is in progress:
  no interview log written in the last 5 minutes, and no `/ws/call` accepted and not closed in
  the last 2 hours.
- Caddy stays up.
- Production is restored by a trap on every exit, and by a `MAX_MIN` deadline (65 minutes by
  default) if this machine goes away.

```bash
export CLOUDSDK_CORE_DISABLE_PROMPTS=1          # otherwise gcloud hangs on a prompt
G="--zone=us-central1-a --project=ai-mock-interview-2-512520"
STAGE=/tmp/ami-loadtest-stage

# 1. Stage and copy, world-readable (BUGS.md #19). The ref must be the VM's commit:
gcloud compute ssh ami-backend $G --command 'git -C ~/ai-mock-interview log -1 --oneline'
tests/load/stage.sh "$STAGE" HEAD
gcloud compute ssh ami-backend $G --command 'rm -rf ~/loadtest && mkdir -p ~/loadtest'
gcloud compute scp $G --recurse "$STAGE"/* ami-backend:~/loadtest/
gcloud compute ssh ami-backend $G --command 'chmod -R a+rX ~/loadtest && ls -lR ~/loadtest'

# 2. Dry run, with production still up, on other ports: the container imports and serves,
#    and one interview runs end to end over the internet (it proves ICE through this
#    machine's NAT). The container removes itself after 400 s.
gcloud compute ssh ami-backend $G --command 'img=$(docker inspect -f {{.Image}} ami-backend-1);
  docker run -d --name ami-loadtest-dry --network host --memory 800m -v ~/loadtest:/loadtest:ro \
    "$img" python /loadtest/server.py --out /tmp/out --port 8011 --probe-port 8012 &&
  (setsid nohup sh -c "sleep 400; docker rm -f ami-loadtest-dry" >/dev/null 2>&1 </dev/null &)'
gcloud compute ssh ami-backend $G -- -N -L 8011:127.0.0.1:8011 -L 8012:127.0.0.1:8012 &
DRY=$!
backend/.venv/bin/python tests/load/client.py level --sessions 1 --hold 200 \
  --url ws://127.0.0.1:8011/ws/dev --probe http://127.0.0.1:8012 --out /tmp/ami-load-dry
kill $DRY

# 3. Check that no interview is in progress.
gcloud compute ssh ami-backend $G --command 'bash ~/loadtest/vm_run.sh check'

# 4. Stop production and start the test server, detached (it restores production on exit).
gcloud compute ssh ami-backend $G --command 'mkdir -p ~/loadtest-out && chmod 777 ~/loadtest-out &&
  (setsid nohup bash ~/loadtest/vm_run.sh run >~/loadtest-out/vm_run.log 2>&1 </dev/null &) &&
  sleep 25 && cat ~/loadtest-out/vm_run.log'

# 5. Tunnel the signalling and the probe. The media goes over UDP directly; the firewall allows
#    32768-60999. Then run the levels: 5 minutes each, stopping after the first failure.
gcloud compute ssh ami-backend $G -- -N -L 8001:127.0.0.1:8001 -L 8002:127.0.0.1:8002 &
TUNNEL=$!
curl -fsS http://127.0.0.1:8001/health
backend/.venv/bin/python tests/load/client.py run --levels 1,2,3,4,5,6 --hold 300 \
  --out /tmp/ami-load-vm/client

# 6. Restore production. vm_run.sh verifies it as well: the container is healthy, and
#    GET https://ai-mock-interview-3he.pages.dev/api/rtc/config answers 401.
gcloud compute ssh ami-backend $G --command 'touch ~/loadtest-out/DONE; sleep 60;
  tail -8 ~/loadtest-out/vm_run.log; cat ~/loadtest-out/downtime.txt'
kill $TUNNEL
curl -s -o /dev/null -w '%{http_code}\n' https://ai-mock-interview-3he.pages.dev/api/rtc/config

# 7. Collect the probe, the sampler and the server log, then clear the test output on the VM.
gcloud compute ssh ami-backend $G --command 'cd ~/loadtest-out && tar czf ~/loadtest-results.tgz \
  probe.jsonl stalls.log sampler server.log vm_run.log downtime.txt logs/interviews/*.summary.json'
gcloud compute scp $G ami-backend:~/loadtest-results.tgz /tmp/ami-load-vm/
backend/.venv/bin/python tests/load/client.py table --out /tmp/ami-load-vm/client \
  --sampler /tmp/ami-load-vm/results/sampler      # after untarring into results/
gcloud compute ssh ami-backend $G --command 'rm -rf ~/loadtest-out ~/loadtest-results.tgz'
```

- `gcloud` here is the Windows Cloud SDK, run from WSL. Its `gcloud` script uses WSL's Python
  and OpenSSH, so the `-L` tunnel listens on WSL's 127.0.0.1.
- Don't `pkill -f` a pattern that appears in your own command line: it kills the shell that
  runs it. On the VM, `vm_run.sh` and `sampler.sh` stop their own children.

If something goes wrong in the middle, `touch ~/loadtest-out/DONE` on the VM ends the run and
restores production. `bash ~/loadtest/vm_run.sh restore` restores and verifies it by hand.
