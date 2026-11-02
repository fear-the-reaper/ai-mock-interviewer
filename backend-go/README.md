# backend-go: the Go backend (phase 1, AMI-60)

The owner ordered the Python backend (`backend/`) rewritten in Go, in phases. Phase 1 is the
part that costs CPU: the media path. It sits behind a dev room that speaks the Python dev room's
protocol exactly, so QA's load harness (`tests/load/client.py`) drives it unchanged.

- **What's here:** WebRTC (pion), Opus both ways (libopus through cgo), the Live bridge with its
  output gate, a scripted fake Live, the real Vertex Live client (built and unit-tested only), a
  minimal interview loop for the dev room, per-interview logs, and the load-test server.
- **What isn't yet:** the real Brain (Check/Flow, grading, analysis), the transcript gate
  (AMI-31), `/ws/call` with auth, the REST API, Supabase. [PORT_PLAN.md](PORT_PLAN.md) maps
  every Python module to its Go package and orders the remaining phases.
- **Results:** [RESULTS.md](RESULTS.md) compares Go and Python CPU on the harness.

The Python backend stays the production backend until the Go one reaches parity and the owner
switches.

## Layout

| Path | What it is | Python counterpart |
|---|---|---|
| `cmd/server` | The server: `/health`, and with `DEV_ROOM=1` `/dev` and `/ws/dev` | `app/main.py` |
| `cmd/loadserver` | The load-test server: the dev room on the fake Live, plus the probe | `tests/load/server.py` |
| `internal/server` | The `/ws/dev` route (name gate, 4422/4429/1000), the session (reader, writer, bridge, loop), the slot cap | `routes/dev.py`, `routes/_session.py`, `slots.py` |
| `internal/rtc` | pion peer: answer, inbound Opus → 16 kHz → Live, paced outbound Opus, server-side `playback_done` | `rtc.py` |
| `internal/call` | The shared Call: queues, state, mic accounting, inactivity clock, connection info, ordered JSON events | `call.py` |
| `internal/live` | The `Session` interface, `BuildConfig`, the `next_line` tool, the voice prompts, the Bridge | `live/session.py`, `live/tools.py`, `live/prompt.py` |
| `internal/live/fakelive` | The scripted Live | `tests/load/fake_live.py` |
| `internal/live/vertex` | The real Live client on `google.golang.org/genai` (Vertex AI) | `live/session.py` `default_connect` |
| `internal/interview` | The scripted dev Brain and the loop | `brain.py` `InterviewLoop`, `tests/fakes/lm.py` |
| `internal/logx` | `time LEVEL [actor] message` logs and the per-interview files | `log.py`, `interview_log.py` |
| `internal/netconfig` | `ICE_SERVERS` parsing | `netconfig.py` |
| `internal/probe` | The load probe (`/probe` on 127.0.0.1:8002) | `tests/load/server.py` `Probe` |
| `samples/` | The dev room's bank, embedded in the binary | `backend/samples/general-bank-v2.json` |
| `cmd/cpucap` | Runs a command under a cgroup-style CPU quota, for the e2-micro estimate | – |
| `scripts/` | `measure.sh` (one level, CPU from `/proc`), `interleave.sh` (the comparison), `capped.sh` (one capped level) | `backend/logs/ami59/measure.sh` |

## Build

Needs Go and libopus with pkg-config (`sudo apt install libopus-dev libopusfile-dev pkg-config`).

```bash
cd backend-go
go build -o bin/ ./cmd/...          # bin/server, bin/loadserver and bin/cpucap
```

- `go.mod` says `go 1.24.0` and `toolchain go1.26.10`.
  - google.golang.org/genai needs Go 1.24 from v1.58 on, and v1.58 is the first version that
    sends `next_line`'s `behavior: NON_BLOCKING` to Vertex (`DECISIONS.md`).
  - With the installed Go 1.23, the `go` command fetches go1.26.10 by itself (the default
    `GOTOOLCHAIN=auto`). Go 1.23 itself is out of support.
- libopusfile is only needed by a part of hraban/opus this code doesn't use. Without it, build
  with `go build -tags nolibopusfile -o bin/ ./cmd/...`.

## The green gates

```bash
cd backend-go
gofmt -l .                  # prints nothing
go vet ./...
golangci-lint run ./...     # 0 issues (.golangci.yml: the standard set plus revive, errorlint, gocritic, ...)
go test -race ./...         # about 40 s; no network beyond 127.0.0.1, no Gemini
```

- **Getting golangci-lint:** `go install github.com/golangci/golangci-lint/v2/cmd/golangci-lint@v2.15.0`.
- **Coverage:** `go test -cover ./...` gives 83.6% overall, with every `internal/` package at 82% or more.
- **Fuzz targets:** five, for the ICE parser, the SDP candidate counter, the Python repr, names and templates, and the Live message decoder. For example `go test -run=^$ -fuzz=FuzzParseIceServers -fuzztime=30s ./internal/netconfig/`.
- **Benchmarks** cover the per-chunk work and the log line: `go test -run=^$ -bench=. ./internal/call/ ./internal/live/fakelive/ ./internal/logx/`.

The tests include:
- a real pion-to-pion call on loopback, with audio both ways and server-side `playback_done`;
- a whole dev-room interview over the real WebSocket protocol with a pion "browser", to
  `COMPLETE` and close 1000;
- the Vertex Live client against a local fake websocket server: its setup message is checked
  against `build_config` field by field.

`scripts/check_secrets.sh` (run by `make test`) already scans `backend-go/`.

## Run the dev room

```bash
cd backend-go
DEV_ROOM=1 LM_FAKE=1 HOST=0.0.0.0 PORT=8000 \
  LIVE_FAKE_VOICE=../calibration/clips/challenge-strong.wav bin/server
# open http://localhost:8000/dev
```

- **Live:** the fake by default (`LIVE_MODE=fake`); see "The owner's one real test" for Vertex.
  `LIVE_FAKE_VOICE` is the interviewer's voice clip (16 or 24 kHz mono 16-bit WAV); without it
  the fake speaks speech-shaped noise.
- **The interview:** `samples/general-bank-v2.json` with the Python fake LM's lines: the
  greeting, "Okay. Next question: FAKE FLOW." four times, the closing, then the spoken feedback.
- **Logs:** one per interview, `logs/interviews/<stamp>_<id>.log` (DEBUG) with `.summary.json`
  and `.report.json`. The page shows the path (`log_file`).
- **TLS:** the page needs `https` for the microphone off localhost. Set `TLS_CERT_FILE` and
  `TLS_KEY_FILE` (for example `../backend/dev-certs/cert.pem` and `key.pem` from `make dev-certs`).

Settings come from the environment, with the Python backend's names and defaults: `ENV`,
`HOST` (127.0.0.1), `PORT` (8000), `ICE_SERVERS`, `MAX_CONCURRENT_INTERVIEWS`, `DEV_ROOM`,
`LM_FAKE`, `DEV_BANK`, `INACTIVITY_WARN_S`, `INACTIVITY_CANCEL_S`, `VAD_SILENCE_MS`,
`MIC_ENERGY_THRESHOLD`, `ANSWER_BUFFER_MAX_S`, `NEXT_LINE_BLOCKING`, `VOICE_PROMPT`,
`INTERVIEW_LOGS`, `LOG_DIR`, `LOG_LEVEL`, `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION`,
`LIVE_MODEL`, `ALLOW_REAL_MODEL_CALLS`, and `LIVE_MODE` (`fake` | `vertex`). The fake Live's
pacing takes the harness's `LOAD_*` variables (`LOAD_CHUNK_MS`, `LOAD_SPEED`, ...). No `.env`
file is read; phase 1 needs no secret.

## Run the load harness against it

`bin/loadserver` is `tests/load/server.py` for Go. It:
- listens on 127.0.0.1:8001 (the app) and 127.0.0.1:8002 (the probe, same JSON);
- forces the dev room, the fake Live and Google STUN;
- blanks every Supabase and GCP setting, and refuses to start with `ALLOW_REAL_MODEL_CALLS` set.

QA's client then runs unchanged:

```bash
R=$(git rev-parse --show-toplevel); OUT=/tmp/ami-load-go     # any directory without a .env
env -u ALLOW_REAL_MODEL_CALLS $R/backend-go/bin/loadserver --out $OUT/server \
  --voice $R/calibration/clips/challenge-strong.wav &
SERVER=$!
$R/backend/.venv/bin/python $R/tests/load/client.py level --sessions 1 --hold 240 --out $OUT/client
$R/backend/.venv/bin/python $R/tests/load/client.py level --sessions 3 --hold 200 --out $OUT/client
$R/backend/.venv/bin/python $R/tests/load/client.py table --out $OUT/client
kill $SERVER
```

For CPU time per interview-minute, with a fresh server per level:

```bash
scripts/measure.sh <label> go <out-dir> 300 3     # or `py` for tests/load/server.py
scripts/interleave.sh <out-dir> 300                # Python, Go, Go, Python (about 65 minutes)
```

The probe's `lag_ms` is the Go analogue of the event-loop lag the harness judges: ten samples a
second of how late a 100 ms sleep wakes up. Go has no single event loop, so this measures the
scheduler and timers under load. RESULTS.md explains it.

For the e2-micro estimate, `scripts/capped.sh <label> <out-dir> 300 <n>` runs one level against
a load server limited as `docker run --cpus=0.25` would limit it (`CAP_QUOTA=25ms` per 100 ms,
the default). It uses `bin/cpucap`, pinned to 2 CPUs with `GOMAXPROCS=2`. `CAP_QUOTA=12500us`
is the speed-adjusted variant. Why it isn't Docker is in [RESULTS.md](RESULTS.md).

## The owner's one real test (Gemini Live, owner only)

Agents never run this (CLAUDE.md rule 8). It runs the dev room on real Vertex Live, with the
scripted dev Brain's lines (phase 1 has no real Brain). It uses Application Default Credentials,
so `gcloud auth application-default login` must have been run, and the project needs the Live
model enabled, as for the Python backend.

```bash
cd backend-go && go build -o bin/ ./cmd/server && \
DEV_ROOM=1 LIVE_MODE=vertex ALLOW_REAL_MODEL_CALLS=1 \
  GOOGLE_CLOUD_PROJECT=<your project> GOOGLE_CLOUD_LOCATION=us-central1 LIVE_MODEL=gemini-3.8-live \
  HOST=127.0.0.1 PORT=8000 bin/server
# open http://localhost:8000/dev, enter a name, Start; answer the greeting, then press End
```

What to look for in `logs/interviews/<stamp>_dev-<id>.log`:
- `[live ] connecting model=gemini-3.8-live project=…` then `[live ] connected`: Vertex took
  the setup, so `next_line` went out as `NON_BLOCKING` and the voice prompt was accepted.
- `[live ] turn=0 next_line called` after `send text turn 'Begin.'`, then
  `turn=1 interviewer starts speaking` and `state THINKING→SAYING`: the tool call and the gate.
- `[rtc  ] playback_done turn=1`, then `state SAYING→LISTENING`: server-side playback.
- `[live ] heard user: "…"` after you answer, and a second `next_line called`.
- No `session failed`, no `off-script` warnings.

Without `ALLOW_REAL_MODEL_CALLS=1`, `LIVE_MODE=vertex` refuses to start.
