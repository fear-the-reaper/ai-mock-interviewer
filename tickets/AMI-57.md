Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md
Owner: QA

# AMI-57: Load test the deployed e2-micro backend with fake Gemini (3 pts)

## Summary

The owner needs at least 4 people interviewing at the same time. The production backend is one uvicorn process on a GCP e2-micro (2 shared vCPUs, about 0.25 vCPU sustained with short bursts above that; 969 MB RAM plus 2 GB swap; container `mem_limit 800m`). Nothing in the code caps the number of concurrent interviews.

This ticket measures how many simultaneous interviews that VM handles before audio or turn-taking degrades. It runs on the real VM, with the real server path, and with Gemini faked. The result decides whether to resize the VM (e2-small or e2-medium) and where to set a concurrency cap.

## Rules

- **No Gemini or Gemini Live calls (CLAUDE.md rule 8).**
  - Live is replaced by a scripted fake `connect` and Flash by `LM_FAKE=1`. `ALLOW_REAL_MODEL_CALLS` is never set.
  - The test server gets a minimal env. Do not pass `deploy/.env.production`: no Supabase keys and no GCP project, because the dev room needs neither.
- **No credentials** in the harness, the results or the logs (rule 1). `scripts/check_secrets.sh` stays clean.
- **Production downtime is allowed only for the test run.**
  - Before stopping the production `backend` container, check that no interview is in progress: no interview log under `logs/interviews/` written in the last 5 minutes, and no open `/ws/call` in the recent `[ws]` lines.
  - Caddy stays up.
  - Restore with `docker compose up -d backend` in `~/ai-mock-interview/deploy`, on success or failure (use a trap). Then verify `GET https://ai-mock-interview-3he.pages.dev/api/rtc/config` reaches the backend (401 without a token) and the container is healthy.
  - Keep the downtime as short as possible: prove the harness locally first.
- **No commits.**
  - Copy the harness to the VM with `gcloud compute scp` into `~/loadtest/`, not into the repo checkout.
  - The container runs as non-root, so the copied files must be world-readable (BUGS.md #19: never under `umask 077`).
- **gcloud:**
  - Run `export CLOUDSDK_CORE_DISABLE_PROMPTS=1` first, otherwise gcloud hangs.
  - Always pass `--zone=us-central1-a --project=ai-mock-interview-2-512520`.

## Harness (`tests/load/`)

1. **`server.py`** runs the real app with uvicorn, using the production flags.
   - Settings: `ENV=development`, `DEV_ROOM=1`, `LM_FAKE=1`, `INTERVIEW_LOGS=1`, the production `LOG_LEVEL`, `ICE_SERVERS` set to Google STUN, bound to `127.0.0.1:8001`.
   - **Only the Live connect function is patched.** Everything else is the code production runs:
     - `app/rtc.py` (aiortc, Opus, resampling);
     - `LiveBridge` (the transcript gate included);
     - `Brain` with the fake LM;
     - `Call`;
     - the per-interview DEBUG logs.
   - **The fake (`LoadLiveSession`) behaves like Gemini Live does for the bridge.** The reference for the message order is `backend/tests/fakes/live.py` and `backend/tests/test_live_session.py`.
     - It answers each Brain instruction with a `next_line` tool call.
     - After the tool response, it streams the `say` line as speech-like 24 kHz 16-bit PCM in about 40 ms chunks, at about 1.5× real time as Live does. Use a real voice clip or noise-shaped audio, not constant bytes.
     - Alongside the audio it sends `output_transcription` carrying the `say` text, so the gate passes. It ends the turn with `turn_complete`.
     - It consumes the mic audio. After the candidate's answer, it emits an `input_transcription` with plausible answer text (above `TRANSCRIPT_MIN_WORDS_PER_10S`) and ends the turn the way Live does.
     - It approximates google-genai's serialization cost by base64- and JSON-encoding each mic chunk and decoding base64 for each output chunk.
   - **Probes:**
     - event-loop lag: sleep 100 ms and record the drift, logged every second;
     - process CPU and RSS every second.
2. **`client.py`** runs N concurrent aiortc peers. Each one goes through `/ws/dev`: `hello` with a name, then `offer`, then `answer`.
   - It plays clips from `calibration/clips/` as the microphone, answering 1–2 s after each interviewer line ends.
   - It receives Maya's audio and runs the interview to its end, or to a fixed duration per level.
   - **Per session it records:**
     - connect and ICE time;
     - inbound audio frame inter-arrival: the share of gaps over 60 ms, plus p95 and p99 jitter;
     - interviewer latency, from the end of the candidate's audio to the first interviewer audio;
     - the end status, and any ICE failure or close.
3. **`sampler.sh`** runs on the VM, every second: `vmstat` (including `st`, the steal time), `docker stats` for the test container, free memory, and swap in/out.

## Run

1. **Local smoke test:** 1 and then 3 sessions against `server.py` on this machine. This proves the harness before the VM is touched.
2. **VM setup:**
   - Stop the production `backend` container (see Rules).
   - Start the test container from the same image compose builds, with host networking, `--memory 800m`, `tests/load` bind-mounted read-only, and the command overridden to run `server.py`.
   - The client runs on this machine (WSL). Signalling goes through an SSH tunnel: `gcloud compute ssh ami-backend … -- -N -L 8001:127.0.0.1:8001`. Media travels over UDP directly; the firewall allows 32768–60999.
3. **Levels:** run N = 1, 2, 3, 4, 5, 6, and stop after the first clear failure.
   - Hold each level for at least 5 minutes. The e2-micro bursts above its baseline for short periods, so short runs overstate capacity.
   - Record steal time throughout.
4. **Restore production** and verify it (see Rules).

## A level passes when all of these hold

- Event-loop lag p95 ≤ 50 ms.
- Inbound audio gaps over 60 ms in ≤ 1% of frames, for every session.
- Interviewer latency p95 is within 500 ms of the 1-session baseline.
- Every session reaches its end with no ICE failure and no unexpected close.
- Container RSS stays below 800 MB, with no sustained swap-in.

## Acceptance Criteria

- [ ] `tests/load/README.md` explains how to run the harness locally and on the VM.
- [ ] `tests/load/RESULTS.md` has:
  - one row per level: CPU average and maximum, steal, loop lag p50 and p95, audio gap %, interviewer latency p50 and p95, RSS, swap and failures;
  - the highest passing N;
  - what failed first;
  - what the fake leaves out: TLS to Vertex, Live's real burst pacing, and the network wait on Flash calls.
- [ ] Production is restored and verified, with the downtime start and end times in RESULTS.md.
- [ ] No Gemini calls; the harness and results contain no credentials; `scripts/check_secrets.sh` is clean; `ruff check` is clean on `tests/load/*.py`.
- [ ] Out of scope: resizing the VM, a concurrency cap, and CPU-limited runs for e2-small or e2-medium. The Manager files those after the results.
