Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md
Owner: Go agent (new role; owns `backend-go/`)
Reference (read-only): `/mnt/d/prosilient/call.cepwa.com` (Windows `D:\prosilient\call.cepwa.com`), especially `internal/`

# AMI-60: Go rewrite, phase 1: the media path in Go, measured against Python (8 pts)

## Why

AMI-57 and AMI-59 (`tests/load/RESULTS.md`) show the Python backend costs about 0.16 vCPU per interview, almost all of it in the audio path: aiortc packet handling, google-genai converting each 20 ms chunk, Opus, SRTP and UDP. It is also capped at about one core by its single event loop. The owner has ordered a rewrite of the backend in Go.

Phase 1 builds the part that costs CPU, the media path, in a way the rest of the rewrite builds on. It measures that part against Python on the same load harness, and maps out the remaining phases.

## Scope

1. **A Go module in `backend-go/`** (Go 1.23 is installed at `/usr/local/go`). The reference project's stack is the default unless there is a reason to differ:
   - pion/webrtc v4;
   - hraban/opus (cgo, libopus);
   - `google.golang.org/genai` for Live;
   - zerolog.
   
   Note any library choice in a `DECISIONS.md` line.
2. **A dev-room endpoint that speaks the Python dev room's protocol exactly**, so QA's harness (`tests/load/client.py`) can drive it unchanged:
   - `/ws/dev`: `hello` with a name, then `offer`, `answer`, and the same events and close codes;
   - read `backend/app/routes/dev.py`, `backend/app/routes/_session.py` and the Shared Contracts in `IMPLEMENTATION_PLAN.md`.
3. **The media path:**
   - **WebRTC:** answer the browser's offer (ICE from `ICE_SERVERS`, same JSON format as `backend/app/netconfig.py`).
   - **Inbound:** mic Opus 48 kHz → PCM → 16 kHz → Live.
   - **Outbound:** Live 24 kHz PCM → 48 kHz → Opus, paced in 20 ms frames on the outbound track.
   - **Same audio facts as `backend/app/rtc.py`:** formats, frame size, mic RMS / energy for the inactivity clock, first-audio and playback-done timing.
4. **A Live bridge interface with two implementations:**
   - **Fake:** mirrors `tests/load/fake_live.py`: the `next_line` tool call, output transcript plus audio at the measured pacing (160 ms chunks at 1.07×), input transcription at the end of an answer, `turn_complete`.
   - **Real:** a Vertex Live client built on `google.golang.org/genai`, with the same config as `backend/app/live/session.py` `build_config`. It only has to compile and pass unit tests against a fake transport. Agents never connect it (see Rules).
5. **A minimal interview loop for the dev room only:** scripted lines like the Python fake LM. Just enough to run an interview through intro → questions → end. The real Brain, Check/Flow, the transcript gate and grading are later phases.
6. **Logging (CLAUDE.md rule 5):**
   - `[actor]` prefixes (`[ws]`, `[rtc]`, `[live]`, …);
   - a per-interview DEBUG log file plus a timing summary under `backend-go/logs/interviews/`;
   - periodic per-second audio summaries, not per-frame lines.
7. **Measurement with QA's harness on this machine:**
   - **Interleaved runs:** Python before, Go, Go, Python after. This host's speed drifts up to 30% over hours.
   - **Fresh server and 300 s per level:** N = 1, 3, 6 and 10 for Go; 1 and 3 for Python.
   - **Metric:** CPU time per interview-minute from `/proc/<pid>/stat`, plus the harness's gap, latency and loop-health numbers.
   - **e2-micro estimate:** if Docker is available locally, also a run of the Go server with `--cpus=0.25`, the e2-micro's total CPU share, to estimate how many interviews it would hold.
8. **`backend-go/PORT_PLAN.md`:** a map of every Python module in `backend/app/` to its Go package, giving for each:
   - size;
   - risk;
   - what can't be ported one-to-one;
   - test strategy: which `backend/tests/` behaviours to port as Go tests.
   
   It also covers how the frontend contract stays identical, Supabase access (Postgres/PostgREST, JWT via JWKS), the LM client with timeouts, retries and timing logs (rule 4), and a proposed phase order with estimates. The Manager files the later tickets from it.

## Rules

- **No Gemini or Gemini Live calls, ever (CLAUDE.md rule 8).**
  - The real Live client is compile-and-unit-test only. Never set `ALLOW_REAL_MODEL_CALLS`, and never point anything at Vertex.
  - Write the exact command the owner would run for one real test into the README, and stop there.
- **No credentials (rule 1).** Copy code patterns from the reference project, never its `.env`, keys, `session.bin`, `dropped_request.json`, `.pcm` files or any config containing secrets. Test values are obviously fake and under 16 characters. `scripts/check_secrets.sh` must stay clean; extend its scan to `backend-go/` only if needed, and say so.
- **Ownership:** you own `backend-go/` only.
  - Don't edit `backend/`, `frontend/` or `tests/load/` (QA's). If the harness needs a change, such as a URL or port flag, report it.
  - You may append a "Go media path" section to `tests/load/RESULTS.md`, or keep results in `backend-go/RESULTS.md` and link them.
- **No commits, no VM, nothing in production.**
- **Green:** `go vet ./...`, `gofmt -l` empty, and `go test ./...` passing (with `-race` where practical). The Python and frontend gates stay green.

## Acceptance Criteria

- [ ] `backend-go/` builds. `README.md` covers building, running, the dev room, running the load harness against it, and the owner's one-real-test command.
- [ ] QA's `tests/load/client.py` runs complete interviews against the Go dev room at N = 1 and 3, with no failures and no audio gaps caused by the server.
- [ ] A results table compares Go and Python CPU per interview-minute, from interleaved runs, plus the Go numbers at N = 6 and 10 and the `--cpus=0.25` estimate if Docker is available.
- [ ] `PORT_PLAN.md` is complete as above.
- [ ] One `DECISIONS.md` line per choice. The plan row is updated.
