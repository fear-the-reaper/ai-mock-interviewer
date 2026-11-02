#!/usr/bin/env python3
"""AMI-57 load client: N concurrent dev-room interviews over WebRTC against tests/load/server.py.

Each interview runs in its own process (so the client's own event loop never shapes the
numbers) and does what the browser does on /ws/dev: `hello` with a name, an `offer`, the
server's `answer`, a `ping` every 25 s, then WebRTC audio both ways. The microphone is a clip
from calibration/clips/, started 1-2 s after each interviewer line has played (the server's
`state: listening`); between answers it sends low room noise. Interviews loop back to back in
each slot until the level's hold time is up; one still running then is ended with `end`, as the
Leave button does.

Per interview it records connect and ICE times, the inbound RTP packet inter-arrival (gaps over
60 ms, p95/p99 jitter), the interviewer latency (end of the candidate's speech to the first
interviewer audio), the end status, and any ICE failure or unexpected close.

    client.py run   --levels 1,2,3,4,5,6 --hold 300 --out DIR   # stops after the first failure
    client.py level --sessions 3 --hold 60 --out DIR
    client.py table --out DIR                                   # the RESULTS.md rows
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import fractions
import json
import math
import random
import re
import subprocess
import sys
import time
import urllib.request
import wave
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
MIC_RATE = 16_000
MIC_SAMPLES = 320  # 20 ms
VOICED_RMS = 0.01
STUN = "stun:stun.l.google.com:19302"
REPLY_TIMEOUT_S = 60  # no interviewer audio this long after an answer: the session failed
SESSION_MAX_S = 900
GAP_MS = 60
WARMUP_S = 2.0  # inbound packets in the first seconds of a call are not judged

# ---- pass criteria (tickets/AMI-57.md) ---------------------------------------------------------
LAG_P95_MAX_MS = 50
GAP_SHARE_MAX = 0.01
LATENCY_P95_SLACK_MS = 500
RSS_MAX_MB = 800
SWAPIN_SUSTAINED_S = 5


def pct(values: list[float], p: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    k = (len(s) - 1) * p / 100
    lo, hi = math.floor(k), math.ceil(k)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def rnd(v: float | None, nd: int = 0) -> float | None:
    return None if v is None else round(v, nd) if nd else round(v)


# ---- one interview (worker process) -------------------------------------------------------------
def load_clips(directory: Path, min_s: float) -> list[dict[str, Any]]:
    clips = []
    for p in sorted(directory.glob("*.wav")):
        with wave.open(str(p)) as w:
            if w.getframerate() != MIC_RATE or w.getnchannels() != 1 or w.getsampwidth() != 2:
                continue
            pcm = w.readframes(w.getnframes())
        if len(pcm) / (MIC_RATE * 2) < min_s:
            continue
        # where the speech ends (last 20 ms frame above the VAD level), for the latency
        import numpy as np

        a = np.frombuffer(pcm[: len(pcm) // 640 * 640], dtype=np.int16).reshape(-1, 320)
        rms = np.sqrt((a.astype(np.float32) ** 2).mean(axis=1)) / 32768
        voiced = np.nonzero(rms >= VOICED_RMS)[0]
        end_s = (int(voiced[-1]) + 1) * 0.02 if len(voiced) else len(pcm) / (MIC_RATE * 2)
        clips.append({"name": p.name, "pcm": pcm, "speech_end_s": end_s})
    if not clips:
        sys.exit(f"client.py: no 16 kHz mono 16-bit clips of {min_s}s+ in {directory}")
    return clips


def _mic_track(seed: int) -> Any:
    import numpy as np
    from aiortc.mediastreams import MediaStreamError, MediaStreamTrack
    from av import AudioFrame

    class Mic(MediaStreamTrack):
        """20 ms frames in real time: the clip being played, else room noise (RMS ~0.001)."""

        kind = "audio"

        def __init__(self) -> None:
            super().__init__()
            rng = np.random.default_rng(seed)
            self._noise = rng.normal(0, 30, MIC_RATE * 4).astype(np.int16).tobytes()
            self._noise_pos = 0
            self._t0: float | None = None
            self._pts = 0
            self._clip: bytes | None = None
            self._pos = 0
            self._started: asyncio.Future[float] | None = None
            self._done: asyncio.Future[float] | None = None

        def play(self, pcm: bytes) -> tuple[asyncio.Future[float], asyncio.Future[float]]:
            loop = asyncio.get_running_loop()
            self._clip, self._pos = pcm, 0
            self._started, self._done = loop.create_future(), loop.create_future()
            return self._started, self._done

        def stop_clip(self) -> None:
            self._clip = None

        def _noise_chunk(self, n: int) -> bytes:
            if self._noise_pos + n > len(self._noise):
                self._noise_pos = 0
            chunk = self._noise[self._noise_pos : self._noise_pos + n]
            self._noise_pos += n
            return chunk

        async def recv(self) -> AudioFrame:
            if self.readyState != "live":
                raise MediaStreamError
            if self._t0 is None:
                self._t0 = time.monotonic()
            wait = self._t0 + self._pts / MIC_RATE - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            n = MIC_SAMPLES * 2
            if self._clip is not None:
                if self._pos == 0 and self._started is not None and not self._started.done():
                    self._started.set_result(time.monotonic())
                chunk = self._clip[self._pos : self._pos + n]
                self._pos += n
                if len(chunk) < n:
                    chunk += self._noise_chunk(n - len(chunk))
                if self._pos >= len(self._clip):
                    self._clip = None
                    if self._done is not None and not self._done.done():
                        self._done.set_result(time.monotonic())
            else:
                chunk = self._noise_chunk(n)
            frame = AudioFrame(format="s16", layout="mono", samples=MIC_SAMPLES)
            frame.planes[0].update(chunk)
            frame.sample_rate = MIC_RATE
            frame.pts = self._pts
            frame.time_base = fractions.Fraction(1, MIC_RATE)
            self._pts += MIC_SAMPLES
            return frame

    return Mic()


class Packets:
    """Arrival time of every inbound RTP packet (patched into aiortc's receiver)."""

    arrivals: list[float] = []
    seqs: list[int] = []

    @classmethod
    def install(cls) -> None:
        from aiortc.rtcrtpreceiver import RTCRtpReceiver

        orig = RTCRtpReceiver._handle_rtp_packet

        async def handle(self: Any, packet: Any, arrival_time_ms: int) -> None:
            cls.arrivals.append(time.monotonic())
            cls.seqs.append(packet.sequence_number)
            await orig(self, packet, arrival_time_ms)

        RTCRtpReceiver._handle_rtp_packet = handle  # type: ignore[method-assign]

    @classmethod
    def reset(cls) -> None:
        cls.arrivals, cls.seqs = [], []

    @classmethod
    def summary(cls) -> dict[str, Any]:
        arr = cls.arrivals
        if len(arr) < 3:
            return {"packets": len(arr)}
        start = arr[0] + WARMUP_S
        gaps: list[float] = []  # inter-arrival, ms
        late = lossy = 0  # gaps over 60 ms with no packet missing (sent late) / with packets lost
        for i in range(1, len(arr)):
            if arr[i - 1] < start:
                continue
            g = (arr[i] - arr[i - 1]) * 1000
            gaps.append(g)
            if g > GAP_MS:
                if (cls.seqs[i] - cls.seqs[i - 1]) % 65536 == 1:
                    late += 1
                else:
                    lossy += 1
        jitter = [abs(g - 20) for g in gaps]
        span = 0
        prev = cls.seqs[0]
        for s in cls.seqs[1:]:
            span += (s - prev) % 65536
            prev = s
        n = max(1, len(gaps))
        return {
            "packets": len(arr),
            "judged": len(gaps),
            "gaps_over_60": late + lossy,
            "gap_share": round((late + lossy) / n, 5),
            "late_gaps_over_60": late,
            "late_share": round(late / n, 5),
            "loss_gaps_over_60": lossy,
            "max_gap_ms": rnd(max(gaps) if gaps else None),
            "jitter_p95_ms": rnd(pct(jitter, 95), 1),
            "jitter_p99_ms": rnd(pct(jitter, 99), 1),
            "lost": max(0, span + 1 - len(arr)),
        }


async def _loop_lag(samples: list[float]) -> None:
    loop = asyncio.get_running_loop()
    while True:
        t = loop.time()
        await asyncio.sleep(0.1)
        samples.append((loop.time() - t - 0.1) * 1000)


async def run_session(
    url: str, name: str, clips: list[dict[str, Any]], rng: random.Random, deadline: float
) -> dict[str, Any]:
    import numpy as np
    import websockets
    from aiortc import RTCConfiguration, RTCIceServer, RTCPeerConnection, RTCSessionDescription

    rec: dict[str, Any] = {
        "name": name,
        "started_at": round(time.time(), 3),
        "status": None,
        "cut": False,
        "errors": [],
        "pc_states": [],
        "ice_states": [],
        "says": {},
        "answers": [],
        "latencies_ms": [],
    }
    Packets.reset()
    lag: list[float] = []
    lag_task = asyncio.create_task(_loop_lag(lag))
    tasks: set[asyncio.Task[Any]] = set()
    onsets: list[float] = []
    voiced = {"last": -1e9}
    t0 = time.monotonic()
    t_offer: float | None = None
    ws: Any = None
    pc: Any = None
    ended = asyncio.Event()
    ended_at: dict[str, float] = {}
    closing = {"us": False}
    drops: list[tuple[float, str]] = []  # peer connection failed/closed, not by us

    def since_offer() -> int | None:
        return None if t_offer is None else round((time.monotonic() - t_offer) * 1000)

    async def inbound(track: Any) -> None:
        with contextlib.suppress(Exception):
            while True:
                frame = await track.recv()
                now = time.monotonic()
                a = frame.to_ndarray().astype(np.float32)
                if float(np.sqrt((a * a).mean())) / 32768 >= VOICED_RMS:
                    if now - voiced["last"] > 0.3:
                        onsets.append(now)
                        if rec.get("first_audio_ms") is None:
                            rec["first_audio_ms"] = since_offer()
                    voiced["last"] = now

    mic = _mic_track(rng.randrange(1 << 30))
    pending: dict[str, asyncio.Task[Any] | None] = {"answer": None}
    state = {"spoken_since_answer": False, "last_clip": None, "waiting_reply_since": None}

    async def answer() -> None:
        await asyncio.sleep(rng.uniform(1.0, 2.0))
        choices = [c for c in clips if c["name"] != state["last_clip"]] or clips
        clip = rng.choice(choices)
        state["last_clip"] = clip["name"]
        started, done = mic.play(clip["pcm"])
        t_start = await started
        await done
        speech_end = t_start + clip["speech_end_s"]
        rec["answers"].append({"clip": clip["name"], "end": speech_end})
        state["waiting_reply_since"] = speech_end
        state["spoken_since_answer"] = False

    def cancel_answer(why: str | None = None) -> None:
        task = pending["answer"]
        if task is not None and not task.done():
            task.cancel()
            mic.stop_clip()
            if why:
                rec.setdefault("notes", []).append(f"answer cancelled: {why}")
        pending["answer"] = None

    try:
        ws = await websockets.connect(url, max_size=None, open_timeout=20, ping_interval=None)
        rec["ws_connect_ms"] = round((time.monotonic() - t0) * 1000)
        pc = RTCPeerConnection(RTCConfiguration(iceServers=[RTCIceServer(urls=[STUN])]))
        pc.addTrack(mic)

        @pc.on("track")
        def on_track(track: Any) -> None:
            if track.kind == "audio":
                t = asyncio.create_task(inbound(track))
                tasks.add(t)

        @pc.on("connectionstatechange")
        def on_conn() -> None:
            st = pc.connectionState
            rec["pc_states"].append([since_offer(), st])
            if st == "connected" and rec.get("connected_ms") is None:
                rec["connected_ms"] = since_offer()
            if st in ("failed", "closed") and not closing["us"]:
                drops.append((time.monotonic(), st))

        @pc.on("iceconnectionstatechange")
        def on_ice() -> None:
            st = pc.iceConnectionState
            rec["ice_states"].append([since_offer(), st])
            if st in ("connected", "completed") and rec.get("ice_ms") is None:
                rec["ice_ms"] = since_offer()
            if st == "failed":
                rec["ice_failed"] = True

        tg = time.monotonic()
        await pc.setLocalDescription(await pc.createOffer())  # gathers every candidate (STUN)
        rec["gather_ms"] = round((time.monotonic() - tg) * 1000)
        # The page sends `hello` and its offer back to back (it trickles candidates; aiortc
        # gathers them all first, so it gathers before `hello` to keep the same timing).
        await ws.send(json.dumps({"event": "hello", "name": name}))
        t_offer = time.monotonic()
        await ws.send(json.dumps({"event": "offer", "sdp": pc.localDescription.sdp}))

        async def pinger() -> None:
            while True:
                await asyncio.sleep(25)
                await ws.send(json.dumps({"event": "ping"}))

        tasks.add(asyncio.create_task(pinger()))
        end_sent = False
        while True:
            if ended.is_set() and time.monotonic() - ended_at["t"] > 15:
                rec["errors"].append("socket still open 15s after `ended`")
                break
            now_wall = time.time()
            if not end_sent and (now_wall >= deadline or time.monotonic() - t0 > SESSION_MAX_S):
                end_sent, rec["cut"] = True, True
                await ws.send(json.dumps({"event": "end"}))
            since = state["waiting_reply_since"]
            if not end_sent and since is not None and time.monotonic() - since > REPLY_TIMEOUT_S:
                rec["errors"].append(f"no interviewer audio {REPLY_TIMEOUT_S}s after an answer")
                end_sent = True
                await ws.send(json.dumps({"event": "end"}))
            try:
                raw = await asyncio.wait_for(ws.recv(), 1.0)
            except TimeoutError:
                continue
            if isinstance(raw, bytes):
                rec["binary_frames"] = rec.get("binary_frames", 0) + 1
                continue
            ev = json.loads(raw)
            kind = ev.get("event")
            if kind == "answer":
                await pc.setRemoteDescription(RTCSessionDescription(sdp=ev["sdp"], type="answer"))
                rec["answer_ms"] = since_offer()
            elif kind == "state":
                s = ev.get("state")
                if s == "saying":
                    cancel_answer("the interviewer spoke")
                    state["spoken_since_answer"] = True
                    state["waiting_reply_since"] = None
                elif s == "listening" and state["spoken_since_answer"] and not end_sent:
                    cancel_answer()
                    pending["answer"] = asyncio.create_task(answer())
                    tasks.add(pending["answer"])
            elif kind == "say":
                k = str(ev.get("kind"))
                rec["says"][k] = rec["says"].get(k, 0) + 1
            elif kind == "ended":
                rec["status"] = ev.get("status")
                ended.set()
                ended_at["t"] = time.monotonic()
                cancel_answer()
            elif kind == "timings":
                rec["server"] = {
                    k: ev.get(k)
                    for k in (
                        "status",
                        "turns",
                        "off_script_turns",
                        "gated_drops",
                        "line_reprompts",
                        "lines_given_up",
                        "fidelity_min",
                        "response_to_audio_ms",
                        "brain_wait_ms",
                        "wall_ms",
                    )
                }
            elif kind == "log_file":
                rec["log_file"] = ev.get("path")
            elif kind == "error":
                rec["errors"].append(f"server error: {ev.get('detail')}")
    except websockets.ConnectionClosed as e:
        rec["close_code"] = e.rcvd.code if e.rcvd else None
        if not ended.is_set():
            rec["errors"].append(f"socket closed before `ended` (code={rec['close_code']})")
    except Exception as e:  # noqa: BLE001  any failure is the session's result
        rec["errors"].append(f"{type(e).__name__}: {e}")
    finally:
        closing["us"] = True
        for t in tasks:
            t.cancel()
        lag_task.cancel()
        if pc is not None:
            with contextlib.suppress(Exception):
                await pc.close()
        if ws is not None:
            with contextlib.suppress(Exception):
                await ws.close()
    for t_drop, st in drops:
        # The server closes its peer right after sending `ended`; a drop before that is a failure.
        if "t" not in ended_at or t_drop < ended_at["t"] - 3:
            rec["errors"].append(f"peer connection {st} before the end")
            rec["ice_failed"] = rec.get("ice_failed") or st == "failed"
    rec["ended_at"] = round(time.time(), 3)
    rec["duration_s"] = round(time.monotonic() - t0, 1)
    rec["rtp"] = Packets.summary()
    for a in rec["answers"]:
        nxt = [o for o in onsets if o > a["end"]]
        lat = (nxt[0] - a["end"]) * 1000 if nxt and nxt[0] - a["end"] < REPLY_TIMEOUT_S else None
        a["latency_ms"] = rnd(lat)
        a.pop("end")
        if lat is not None:
            rec["latencies_ms"].append(round(lat))
    rec["client_lag_p95_ms"] = rnd(pct(lag, 95), 1)
    rec["ok"] = session_ok(rec)
    return rec


def session_ok(rec: dict[str, Any]) -> bool:
    if rec.get("ice_failed") or rec["errors"]:
        return False
    if rec["status"] == "COMPLETE":
        return True
    return bool(rec["cut"] and rec["status"] == "ABORTED")


def worker(args: argparse.Namespace) -> None:
    Packets.install()
    clips = load_clips(Path(args.clips), args.min_clip_s)
    rng = random.Random(args.seed)
    out = Path(args.result)

    async def main() -> None:
        await asyncio.sleep(args.delay)
        n = 0
        while time.time() < args.deadline - 10:
            n += 1
            rec = await run_session(args.url, f"Load Tester {args.slot}", clips, rng, args.deadline)
            rec |= {"slot": args.slot, "seq": n}
            with out.open("a") as fh:
                fh.write(json.dumps(rec) + "\n")
            print(
                f"slot {args.slot} #{n}: status={rec['status']} ok={rec['ok']} "
                f"{rec['duration_s']}s answers={len(rec['answers'])} "
                f"gaps late={rec['rtp'].get('late_share')} all={rec['rtp'].get('gap_share')} "
                f"lost={rec['rtp'].get('lost')} errors={rec['errors'][:2]}",
                flush=True,
            )
            await asyncio.sleep(rng.uniform(1, 3))

    asyncio.run(main())


# ---- a level (orchestrator) ---------------------------------------------------------------------
def fetch_probe(probe_url: str, since: float, until: float) -> list[dict[str, Any]]:
    try:
        with urllib.request.urlopen(
            f"{probe_url}/probe?since={since}&until={until}", timeout=20
        ) as r:
            return json.loads(r.read())
    except OSError as e:
        print(f"probe unreachable: {e}", file=sys.stderr)
        return []


def server_metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    lags = [x for r in rows for x in r["lag_ms"]]
    cpu = [r["cpu_pct"] for r in rows]
    steal = [r["steal_pct"] for r in rows]
    run = best = 0
    for r in rows:
        run = run + 1 if r["pswpin"] > 0 else 0
        best = max(best, run)
    mem = [r["cg_mem_mb"] for r in rows if r.get("cg_mem_mb") is not None]
    return {
        "probe_seconds": len(rows),
        "lag_p50_ms": rnd(pct(lags, 50), 1),
        "lag_p95_ms": rnd(pct(lags, 95), 1),
        "lag_max_ms": rnd(max(lags) if lags else None),
        "cpu_avg_pct": rnd(sum(cpu) / len(cpu) if cpu else None),
        "cpu_max_pct": rnd(max(cpu) if cpu else None),
        "steal_avg_pct": rnd(sum(steal) / len(steal) if steal else None, 1),
        "steal_max_pct": rnd(max(steal) if steal else None, 1),
        "rss_max_mb": rnd(max((r["rss_mb"] for r in rows), default=None)),
        "cg_mem_max_mb": rnd(max(mem) if mem else None),
        "swap_max_mb": rnd(max((r["swap_mb"] for r in rows), default=None)),
        "pswpin_total": sum(r["pswpin"] for r in rows),
        "pswpout_total": sum(r["pswpout"] for r in rows),
        "swapin_run_max_s": best,
        "sessions_max": max((r["sessions"] for r in rows), default=0),
    }


def judge(level: dict[str, Any], baseline_p95: float | None) -> list[str]:
    s, c = level["server"], level["client"]
    fails = []
    if s["lag_p95_ms"] is None:
        fails.append("no probe data")
    elif s["lag_p95_ms"] > LAG_P95_MAX_MS:
        fails.append(f"loop lag p95 {s['lag_p95_ms']}ms > {LAG_P95_MAX_MS}ms")
    # Judged on the gaps the server caused (no packet missing): the path from this machine to
    # the VM loses packets even with one interview (RESULTS.md); all gaps are reported too.
    if c["late_share_max"] is None or c["late_share_max"] > GAP_SHARE_MAX:
        fails.append(
            f"audio sent late (gaps >60ms, nothing lost) in {c['late_share_max']} of frames "
            "(worst session)"
        )
    if baseline_p95 is not None and c["latency_p95_ms"] is not None:
        if c["latency_p95_ms"] > baseline_p95 + LATENCY_P95_SLACK_MS:
            fails.append(
                f"latency p95 {c['latency_p95_ms']}ms > baseline {baseline_p95}ms + "
                f"{LATENCY_P95_SLACK_MS}ms"
            )
    if c["failed_sessions"]:
        fails.append(f"{c['failed_sessions']} session(s) failed: {c['failures'][:3]}")
    if (s["rss_max_mb"] or 0) >= RSS_MAX_MB:
        fails.append(f"RSS {s['rss_max_mb']}MB ≥ {RSS_MAX_MB}MB")
    if s["swapin_run_max_s"] >= SWAPIN_SUSTAINED_S:
        fails.append(f"swap-in for {s['swapin_run_max_s']}s in a row")
    return fails


def run_level(args: argparse.Namespace, n: int) -> dict[str, Any]:
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob(f"sessions_N{n}_s*.jsonl"):
        old.unlink()
    start = time.time()
    deadline = start + args.hold
    until = time.strftime("%H:%M:%S", time.localtime(deadline))
    print(f"== level N={n}: hold {args.hold}s until {until}", flush=True)
    procs = []
    for slot in range(1, n + 1):
        cmd = [
            sys.executable,
            str(Path(__file__).resolve()),
            "worker",
            "--url", args.url,
            "--slot", str(slot),
            "--deadline", str(deadline),
            "--delay", str((slot - 1) * args.stagger),
            "--clips", args.clips,
            "--min-clip-s", str(args.min_clip_s),
            "--seed", str(1000 * n + slot),
            "--result", str(out / f"sessions_N{n}_s{slot}.jsonl"),
        ]  # fmt: skip
        procs.append(subprocess.Popen(cmd))
    for p in procs:
        p.wait()
    end = time.time()
    sessions = [
        json.loads(line)
        for f in sorted(out.glob(f"sessions_N{n}_s*.jsonl"))
        for line in f.read_text().splitlines()
        if line.strip()
    ]
    lat = [x for s in sessions for x in s["latencies_ms"]]
    shares = [s["rtp"].get("gap_share") for s in sessions]
    late = [s["rtp"].get("late_share") for s in sessions]
    lost = sum(s["rtp"].get("lost", 0) for s in sessions)
    packets = sum(s["rtp"].get("packets", 0) for s in sessions)
    failures = [
        f"{s['name']}#{s['seq']}: {s['status']} {s['errors'][:2]}" for s in sessions if not s["ok"]
    ]
    window = (start + (n - 1) * args.stagger + 30, deadline)  # all slots running, warm
    rows = fetch_probe(args.probe, *window)
    level = {
        "n": n,
        "hold_s": args.hold,
        "start": start,
        "deadline": deadline,
        "end": end,
        "window": window,
        "server": server_metrics(rows),
        "client": {
            "sessions": len(sessions),
            "complete": sum(s["status"] == "COMPLETE" for s in sessions),
            "cut": sum(bool(s["cut"]) and s["status"] != "COMPLETE" for s in sessions),
            "answers": sum(len(s["answers"]) for s in sessions),
            "latency_p50_ms": rnd(pct(lat, 50)),
            "latency_p95_ms": rnd(pct(lat, 95)),
            "gap_share_max": max((x for x in shares if x is not None), default=None),
            "late_share_max": max((x for x in late if x is not None), default=None),
            "loss_pct": rnd(100 * lost / max(1, lost + packets), 2),
            "gap_share_avg": rnd(sum(x for x in shares if x is not None) / max(1, len(shares)), 5),
            "jitter_p95_ms": rnd(
                pct([s["rtp"].get("jitter_p95_ms") or 0 for s in sessions], 50), 1
            ),
            "jitter_p99_max_ms": max(
                (s["rtp"].get("jitter_p99_ms") or 0 for s in sessions), default=None
            ),
            "ice_ms_p50": rnd(
                pct([s["ice_ms"] for s in sessions if s.get("ice_ms") is not None], 50)
            ),
            "client_lag_p95_max_ms": max(
                (s["client_lag_p95_ms"] or 0 for s in sessions), default=None
            ),
            "failed_sessions": len(failures),
            "failures": failures,
        },
    }
    base_file = out / "baseline.json"
    baseline = json.loads(base_file.read_text())["latency_p95_ms"] if base_file.exists() else None
    if n == 1 and level["client"]["latency_p95_ms"] is not None:
        base_file.write_text(json.dumps({"latency_p95_ms": level["client"]["latency_p95_ms"]}))
        baseline = level["client"]["latency_p95_ms"]
    level["baseline_latency_p95_ms"] = baseline
    level["fails"] = judge(level, baseline)
    level["passed"] = not level["fails"]
    (out / f"level_N{n}.json").write_text(json.dumps(level, indent=2))
    print(json.dumps({k: level[k] for k in ("n", "server", "client", "fails")}, indent=2))
    return level


def run_levels(args: argparse.Namespace) -> None:
    for i, n in enumerate(int(x) for x in args.levels.split(",")):
        if i:
            time.sleep(args.rest)
        level = run_level(args, n)
        if not level["passed"]:
            print(f"== N={n} failed: {level['fails']}; stopping")
            break
    print(table(Path(args.out)))


def sampler_metrics(sampler: Path, since: float, until: float) -> dict[str, Any]:
    """The VM sampler's view of a window: vmstat's steal and swap-in, docker stats' CPU and
    memory for the test container."""
    import datetime as dt

    steal, si, dcpu, dmem = [], [], [], []
    vm = sampler / "vmstat.log"
    if vm.exists():
        for line in vm.read_text().splitlines():
            parts = line.split()
            if len(parts) < 19 or not parts[0].isdigit():
                continue
            ts = dt.datetime.strptime(" ".join(parts[-2:]), "%Y-%m-%d %H:%M:%S")
            t = ts.replace(tzinfo=dt.UTC).timestamp()  # the VM's clock is UTC
            if since <= t <= until:
                steal.append(float(parts[16]))
                si.append(float(parts[6]))
    ds = sampler / "docker_stats.log"
    if ds.exists():
        for line in ds.read_text().splitlines():
            stamp, _, rest = line.partition(" ")
            fields = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", rest).split(",")
            if not stamp.isdigit() or len(fields) < 5 or not since <= int(stamp) <= until:
                continue
            with contextlib.suppress(ValueError):
                dcpu.append(float(fields[1].rstrip("%")))
                used = fields[2].split("/")[0].strip()
                scale = {"GiB": 1024, "MiB": 1, "KiB": 1 / 1024}
                unit = next(u for u in scale if used.endswith(u))
                dmem.append(float(used[: -len(unit)]) * scale[unit])
    return {
        "vm_steal_avg": rnd(sum(steal) / len(steal) if steal else None, 1),
        "vm_steal_max": rnd(max(steal) if steal else None),
        "vm_si_seconds": sum(1 for x in si if x > 0),
        "docker_cpu_avg": rnd(sum(dcpu) / len(dcpu) if dcpu else None),
        "docker_cpu_max": rnd(max(dcpu) if dcpu else None),
        "docker_mem_max_mb": rnd(max(dmem) if dmem else None),
    }


def table(out: Path, sampler: Path | None = None) -> str:
    head = (
        "| N | Sessions (complete/cut) | CPU avg / max | Steal avg / max | Loop lag p50 / p95 "
        "| Gaps >60 ms, worst session: sent late / all | Packet loss | Jitter p95 / p99 "
        "| Latency p50 / p95 | RSS max | Swap-in | Failures | Result |"
        "\n|---|---|---|---|---|---|---|---|---|---|---|---|---|"
    )
    rows = [head]
    for f in sorted(out.glob("level_N*.json"), key=lambda p: int(p.stem.split("N")[1])):
        lv = json.loads(f.read_text())
        s, c = lv["server"], lv["client"]
        if sampler is not None:
            lv["sampler"] = sampler_metrics(sampler, *lv["window"])
            f.write_text(json.dumps(lv, indent=2))
        rows.append(
            f"| {lv['n']} | {c['sessions']} ({c['complete']}/{c['cut']}) "
            f"| {s['cpu_avg_pct']}% / {s['cpu_max_pct']}% "
            f"| {s['steal_avg_pct']}% / {s['steal_max_pct']}% "
            f"| {s['lag_p50_ms']} / {s['lag_p95_ms']} ms "
            f"| {100 * (c.get('late_share_max') or 0):.2f}% / "
            f"{100 * (c['gap_share_max'] or 0):.2f}% "
            f"| {c.get('loss_pct')}% "
            f"| {c['jitter_p95_ms']} / {c['jitter_p99_max_ms']} ms "
            f"| {c['latency_p50_ms']} / {c['latency_p95_ms']} ms "
            f"| {s['rss_max_mb']} MB "
            f"| {s['pswpin_total']} pages (max run {s['swapin_run_max_s']} s) "
            f"| {c['failed_sessions']} "
            f"| {'pass' if lv['passed'] else 'FAIL: ' + '; '.join(lv['fails'])} |"
        )
    return "\n".join(rows)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--url", default="ws://127.0.0.1:8001/ws/dev")
    common.add_argument("--probe", default="http://127.0.0.1:8002")
    common.add_argument("--clips", default=str(REPO / "calibration" / "clips"))
    common.add_argument("--min-clip-s", type=float, default=10.0)
    common.add_argument("--out", default=str(HERE / "out" / "client"))
    common.add_argument("--hold", type=float, default=300.0)
    common.add_argument("--stagger", type=float, default=3.0)
    common.add_argument("--rest", type=float, default=20.0)
    lv = sub.add_parser("level", parents=[common])
    lv.add_argument("--sessions", type=int, required=True)
    rn = sub.add_parser("run", parents=[common])
    rn.add_argument("--levels", default="1,2,3,4,5,6")
    tb = sub.add_parser("table", parents=[common])
    tb.add_argument("--sampler", help="the VM's sampler directory, to add its numbers")
    wk = sub.add_parser("worker", parents=[common])
    wk.add_argument("--slot", type=int, required=True)
    wk.add_argument("--deadline", type=float, required=True)
    wk.add_argument("--delay", type=float, default=0.0)
    wk.add_argument("--seed", type=int, default=0)
    wk.add_argument("--result", required=True)
    args = ap.parse_args()
    if args.cmd == "worker":
        worker(args)
    elif args.cmd == "level":
        run_level(args, args.sessions)
    elif args.cmd == "run":
        run_levels(args)
    elif args.cmd == "table":
        print(table(Path(args.out), Path(args.sampler) if args.sampler else None))


if __name__ == "__main__":
    main()
