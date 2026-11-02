#!/usr/bin/env python3
"""AMI-57 load-test server: the production backend with Gemini Live's connect replaced.

Runs `app.main:app` with uvicorn and the production flags (one process, uvloop, proxy headers
from 127.0.0.1, no server header), on 127.0.0.1:8001, with the dev room on and the fake LM:

    ENV=development DEV_ROOM=1 LM_FAKE=1 INTERVIEW_LOGS=1 ICE_SERVERS=<Google STUN>
    LOG_LEVEL=$LOG_LEVEL (production leaves it unset: INFO)

Only `app.live.session.default_connect` is patched (fake_live.make_connect). aiortc, Opus and
the resampling (app/rtc.py), LiveBridge with its gates, the Brain with the fake LM, Call and the
per-interview DEBUG logs are the code production runs. Supabase and GCP are blanked: the dev
room needs neither, and nothing here may reach Gemini (CLAUDE.md rule 8):
`ALLOW_REAL_MODEL_CALLS` makes it refuse to start, and google-genai's Client is replaced by a
stub that raises.

Probes (written to OUT/probe.jsonl, one line a second, and logged as `[load ]`):
- event-loop lag: sleep 100 ms, record the drift (ten samples a second);
- process CPU (all threads) and RSS; the container's memory and swap (cgroup v2);
- host CPU steal and swap-in/out pages (/proc/stat and /proc/vmstat are host-wide).

A probe port (default 8002, 127.0.0.1 only) serves `GET /probe?since=<epoch>&until=<epoch>`,
the probe lines in that window, so the client can judge a level without a shell on the VM. It
is a separate asyncio server, not a route of the app.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import gc
import json
import os
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
GOOGLE_STUN = '[{"urls":"stun:stun.l.google.com:19302"}]'
FORCED = {
    "ENV": "development",
    "DEV_ROOM": "1",
    "LM_FAKE": "1",
    "INTERVIEW_LOGS": "1",
    "ICE_SERVERS": GOOGLE_STUN,
}
# The dev room needs no Supabase and no GCP: blank them, so neither a stray backend/.env nor
# the shell can hand the test server a key or a project.
BLANKED = (
    "GOOGLE_CLOUD_PROJECT",
    "SUPABASE_URL",
    "SUPABASE_SECRET_KEY",
    "SUPABASE_SERVICE_KEY",
    "SUPABASE_JWT_SECRET",
    "SUPABASE_JWKS_URL",
)


def _backend_dir() -> Path:
    if env := os.environ.get("LOAD_BACKEND_DIR"):
        return Path(env)
    if Path("/app/app/main.py").exists():  # the production image
        return Path("/app")
    return HERE.parents[1] / "backend"


def _prepare_env(out: Path) -> None:
    if os.environ.get("ALLOW_REAL_MODEL_CALLS", "").strip().lower() not in ("", "0", "false"):
        sys.exit("server.py: refusing to start with ALLOW_REAL_MODEL_CALLS set (no Gemini calls)")
    os.environ.pop("GOOGLE_APPLICATION_CREDENTIALS", None)
    for k in BLANKED:
        os.environ[k] = ""
    os.environ.update(FORCED)
    os.environ.setdefault("LOG_LEVEL", "INFO")
    os.environ["LOG_DIR"] = str(out / "logs")
    # Settings read `.env` from the working directory: run where there is none.
    os.chdir(out)
    if Path(".env").exists():
        sys.exit(f"server.py: {out}/.env exists; use an output directory without one")
    backend = _backend_dir()
    sys.path.insert(0, str(backend))
    # tests.fakes.lm (LM_FAKE=1) and the dev room's bank and rubric (samples/) are not in the
    # image: stage.sh puts copies beside this file.
    vendored = HERE / "backend_tests"
    if vendored.is_dir() and not (backend / "tests" / "fakes" / "lm.py").exists():
        sys.path.insert(1, str(vendored))
    for key, name in (("DEV_BANK", "general-bank-v2.json"), ("DEV_RUBRIC", "general-rubric.json")):
        staged = HERE / "samples" / name
        if key not in os.environ and not (backend / "samples" / name).exists() and staged.exists():
            os.environ[key] = str(staged)
    sys.path.insert(0, str(HERE))


def _no_gemini() -> None:
    from google import genai

    class _Refused:
        def __init__(self, *_: Any, **__: Any) -> None:
            raise RuntimeError("load test: google-genai Client refused (no Gemini calls)")

    genai.Client = _Refused  # type: ignore[assignment,misc]


# ---- probes --------------------------------------------------------------------------------
def _read(path: str) -> str:
    try:
        return Path(path).read_text()
    except OSError:
        return ""


def _proc_cpu_s() -> float:
    parts = _read("/proc/self/stat").rsplit(")", 1)[-1].split()
    return (int(parts[11]) + int(parts[12])) / os.sysconf("SC_CLK_TCK")  # utime + stime


def _status() -> dict[str, int]:
    out: dict[str, int] = {}
    for line in _read("/proc/self/status").splitlines():
        key, _, rest = line.partition(":")
        if key in ("VmRSS", "VmSwap", "Threads"):
            out[key] = int(rest.split()[0])
    return out


def _host_cpu() -> list[int]:
    line = _read("/proc/stat").splitlines()[0].split()
    return [int(x) for x in line[1:9]]  # user nice system idle iowait irq softirq steal


def _vmstat() -> dict[str, int]:
    out: dict[str, int] = {}
    for line in _read("/proc/vmstat").splitlines():
        k, _, v = line.partition(" ")
        if k in ("pswpin", "pswpout"):
            out[k] = int(v)
    return out


def _cgroup_mb(name: str) -> float | None:
    raw = _read(f"/sys/fs/cgroup/{name}").strip()
    return round(int(raw) / 2**20, 1) if raw.isdigit() else None


def _meminfo_mb(key: str) -> float | None:
    for line in _read("/proc/meminfo").splitlines():
        if line.startswith(key + ":"):
            return round(int(line.split()[1]) / 1024, 1)
    return None


class StallWatch(threading.Thread):
    """Diagnostics: when the event loop has not run a 20 ms heartbeat for STALL_S, sample what
    the loop's thread is doing every 50 ms and write the stack to OUT/stalls.log."""

    STALL_S = 0.25

    def __init__(self, path: Path) -> None:
        super().__init__(name="load-stallwatch", daemon=True)
        self.path = path
        self.last = time.monotonic()
        self.loop_thread: int | None = None
        self.samples = 0

    async def beat(self) -> None:
        self.loop_thread = threading.get_ident()
        while True:
            self.last = time.monotonic()
            await asyncio.sleep(0.02)

    def run(self) -> None:
        with self.path.open("a", buffering=1) as fh:
            while self.samples < 5000:
                time.sleep(0.05)
                stale = time.monotonic() - self.last
                frame = sys._current_frames().get(self.loop_thread or -1)
                if stale < self.STALL_S or frame is None:
                    continue
                self.samples += 1
                stack = "".join(traceback.format_stack(frame, limit=25)[-12:])
                fh.write(f"--- {time.time():.3f} loop stalled {stale * 1000:.0f}ms\n{stack}")


class Probe:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.lines: list[dict[str, Any]] = []
        self._fh = path.open("a", buffering=1)
        # time spent in the cyclic garbage collector per generation, since the last line
        self._gc_ms = [0.0, 0.0, 0.0]
        self._gc_t0 = 0.0
        gc.callbacks.append(self._on_gc)

    def _on_gc(self, phase: str, info: dict[str, int]) -> None:
        if phase == "start":
            self._gc_t0 = time.perf_counter()
        else:
            self._gc_ms[info["generation"]] += (time.perf_counter() - self._gc_t0) * 1000

    async def run(self) -> None:
        from app.log import get_logger
        from fake_live import LoadLiveSession

        log = get_logger("load")
        cpu0, wall0, host0, vm0 = _proc_cpu_s(), time.monotonic(), _host_cpu(), _vmstat()
        lags: list[float] = []
        while True:
            t = time.perf_counter()  # uvloop's loop.time() has 1 ms resolution
            await asyncio.sleep(0.1)
            lags.append((time.perf_counter() - t - 0.1) * 1000)
            if len(lags) < 10:
                continue
            cpu1, wall1, host1, vm1 = _proc_cpu_s(), time.monotonic(), _host_cpu(), _vmstat()
            dt = wall1 - wall0
            dh = [b - a for a, b in zip(host0, host1, strict=True)]
            total = sum(dh) or 1
            st = _status()
            rec = {
                "ts": round(time.time(), 3),
                "lag_ms": [round(x, 1) for x in lags],
                "cpu_pct": round((cpu1 - cpu0) / dt * 100, 1),  # of one vCPU
                "rss_mb": round(st.get("VmRSS", 0) / 1024, 1),
                "swap_mb": round(st.get("VmSwap", 0) / 1024, 1),
                "threads": st.get("Threads", 0),
                "sessions": LoadLiveSession.open_sessions,
                "host_busy_pct": round((total - dh[3] - dh[4]) / total * 100, 1),
                "steal_pct": round(dh[7] / total * 100, 1),
                "pswpin": vm1.get("pswpin", 0) - vm0.get("pswpin", 0),
                "pswpout": vm1.get("pswpout", 0) - vm0.get("pswpout", 0),
                "cg_mem_mb": _cgroup_mb("memory.current"),
                "cg_swap_mb": _cgroup_mb("memory.swap.current"),
                "mem_avail_mb": _meminfo_mb("MemAvailable"),
                "gc_ms": [round(x, 1) for x in self._gc_ms],
            }
            self._gc_ms = [0.0, 0.0, 0.0]
            self._fh.write(json.dumps(rec) + "\n")
            self.lines.append(rec)
            log.info(
                "probe sessions=%d lag max=%.0fms cpu=%.0f%% rss=%.0fMB steal=%.0f%% swapin=%d",
                rec["sessions"],
                max(lags),
                rec["cpu_pct"],
                rec["rss_mb"],
                rec["steal_pct"],
                rec["pswpin"],
            )
            cpu0, wall0, host0, vm0, lags = cpu1, wall1, host1, vm1, []

    async def serve(self, port: int) -> asyncio.base_events.Server:
        async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            try:
                request = (await reader.readline()).decode(errors="replace").split()
                while (await reader.readline()).strip():
                    pass  # headers
                q = parse_qs(urlparse(request[1] if len(request) > 1 else "/").query)
                since = float(q.get("since", ["0"])[0])
                until = float(q.get("until", ["1e12"])[0])
                rows = [r for r in self.lines if since <= r["ts"] <= until]
                body = json.dumps(rows).encode()
                writer.write(
                    b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                    + f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode()
                    + body
                )
                await writer.drain()
            except Exception:  # noqa: BLE001  a bad request must never touch the app
                pass
            finally:
                writer.close()

        return await asyncio.start_server(handle, "127.0.0.1", port)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--port", type=int, default=8001)
    ap.add_argument("--probe-port", type=int, default=8002)
    ap.add_argument("--out", default=os.environ.get("LOAD_OUT", str(HERE / "out")))
    ap.add_argument(
        "--voice",
        default=os.environ.get("LOAD_VOICE", ""),
        help="16 or 24 kHz mono 16-bit WAV for the interviewer (default: voice.wav beside this "
        "file, else synthetic speech-shaped noise)",
    )
    args = ap.parse_args()
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    voice_path = args.voice or (str(HERE / "voice.wav") if (HERE / "voice.wav").exists() else "")
    _prepare_env(out)
    _no_gemini()

    import uvicorn

    import app.live.session as live_session
    from app.config import get_settings
    from fake_live import FakeConfig, Voice, make_connect

    settings = get_settings()
    cfg = FakeConfig.from_env(vad_silence_ms=settings.VAD_SILENCE_MS)
    connect = make_connect(cfg, Voice(voice_path or None, cfg.chunk_ms))
    live_session.default_connect = lambda _settings: connect  # the only patch
    print(f"server.py: fake Live {cfg}", file=sys.stderr, flush=True)

    probe = Probe(out / "probe.jsonl")
    watch = StallWatch(out / "stalls.log")

    class Server(uvicorn.Server):
        async def startup(self, sockets: Any = None) -> None:
            await super().startup(sockets=sockets)
            self._probe_task = asyncio.create_task(probe.run(), name="load-probe")
            self._beat_task = asyncio.create_task(watch.beat(), name="load-heartbeat")
            watch.start()
            self._probe_srv = await probe.serve(args.probe_port)

        async def shutdown(self, sockets: Any = None) -> None:
            self._probe_task.cancel()
            self._beat_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._probe_task
            self._probe_srv.close()
            await super().shutdown(sockets=sockets)

    config = uvicorn.Config(
        "app.main:app",
        host="127.0.0.1",
        port=args.port,
        proxy_headers=True,
        forwarded_allow_ips="127.0.0.1",
        timeout_graceful_shutdown=20,
        server_header=False,
    )
    Server(config).run()


if __name__ == "__main__":
    main()
