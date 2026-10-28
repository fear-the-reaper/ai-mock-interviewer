"""Latency baseline from the per-interview logs (AMI-24).

Reads every ``*.summary.json`` and ``*.log`` under ``backend/logs/interviews/`` and prints a
markdown report: one row per Brain decision (question, audio seconds, words, Check ms, Flow ms,
wait ms, Live end-of-speech → tool call, tool response → first audio, kind), distributions per
metric, correlations of the wait with audio length and words, Live connect time, first-call and
warm-up effects, deadline hits, retries and failures. No network, no model calls.

    make latency-report
    cd backend && .venv/bin/python -m scripts.latency_report [--dir logs/interviews]
"""

from __future__ import annotations

import argparse
import json
import math
import re
import statistics
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1]
DEFAULT_DIR = BACKEND_DIR / "logs" / "interviews"

_TS = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3}) (\w+)\s+\[(\w+)\s*\] (.*)$")
_DECISION = re.compile(
    r"q=(?P<pos>\d+)/(?P<total>\d+) words=(?P<words>\S+) audio=(?P<audio>[\d.]+)s "
    r"(?:input=(?P<input>\S+) )?action=(?P<action>\w+)"
    r"(?P<was> \(was \w+: [^)]*\))? relevant=(?P<relevant>\w+) "
    r"check=(?P<check>-?\d+)ms flow=(?P<flow>-?\d+)ms parallel=(?P<parallel>\d+)ms"
    r"(?P<deadline> deadline_hit)?"
    r"(?: thought=check:(?P<tcheck>-?\w+)/flow:(?P<tflow>-?\w+))?"
)
_NEXT_LINE = re.compile(
    r"turn=(?P<turn>\d+) next_line called id=(?P<id>\S+) nudge=(?P<nudge>\w+) "
    r"eos→tool_call=(?P<eos>[\d.]+|-)ms"
)
_TOOL_RESPONSE = re.compile(
    r"turn=(?P<turn>\d+) tool_response id=(?P<id>\S+) .*brain=(?P<brain>\d+)ms"
)
_FIRST_AUDIO = re.compile(
    r"gate: turn=(?P<turn>\d+) first audio (?P<ms>[\d.]+)ms after the tool response"
)
_LM_START = re.compile(r"(?P<name>\w+Output) attempt=(?P<attempt>\d+) start model=(?P<model>\S+)")
_LM_OK = re.compile(r"(?P<name>\w+Output) attempt=(?P<attempt>\d+) ok (?P<ms>\d+)ms")
_LM_FAIL = re.compile(
    r"(?P<name>\w+Output) attempt=(?P<attempt>\d+) fail (?P<ms>\d+)ms (?P<err>\w+)"
)
_STATE = re.compile(r"state (?P<src>\w+)→(?P<dst>\w+)")
_WARM = re.compile(r"warm-up ok (?P<ms>\d+)ms")


@dataclass
class DecisionRow:
    interview: str
    model: str
    question: str  # "q=2/5"
    audio_s: float
    words: int | None
    check_ms: int | None
    flow_ms: int | None
    wait_ms: int
    eos_to_tool_ms: float | None
    response_to_audio_ms: float | None
    kind: str
    relevant: bool
    deadline_hit: bool
    guarded: str = ""  # "(was follow_up: empty say)"
    inputs: str = ""  # "check:text/flow:precomputed" (AMI-25)
    first_of_interview: bool = False
    check_thought: int | None = None  # AMI-26: thought tokens of the decision's Check call
    flow_thought: int | None = None

    @property
    def perceived_ms(self) -> float:
        """What the candidate hears as silence: end of speech → first interviewer audio."""
        return (self.eos_to_tool_ms or 0) + self.wait_ms + (self.response_to_audio_ms or 0)


@dataclass
class LmCall:
    name: str
    model: str
    attempt: int
    ms: int | None = None
    ok: bool | None = None
    error: str = ""
    audio_s: float = 0.0


@dataclass
class LogData:
    interview: str
    path: Path
    model: str = ""
    live_model: str = ""
    connect_ms: float | None = None
    warm_up_ms: int | None = None
    status: str = ""
    decisions: list[DecisionRow] = field(default_factory=list)
    calls: list[LmCall] = field(default_factory=list)
    retries: int = 0
    failures: int = 0
    deadline_hits: int = 0
    nudges: int = 0
    first_decision_wall_ms: int | None = None  # time from Live connect to the first decision


def _ts(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%d %H:%M:%S.%f")


def _int_or_none(s: str) -> int | None:
    return None if s in ("None", "-") else int(s)


def parse_log(path: Path) -> LogData:
    """Parse one per-interview DEBUG log into decision rows and call records."""
    interview = path.stem.split("_", 1)[1] if "_" in path.stem else path.stem
    data = LogData(interview=interview, path=path)
    connecting_at: datetime | None = None
    connected_at: datetime | None = None
    open_calls: dict[str, tuple[int, float | None]] = {}  # call id → (turn, eos ms)
    pending_decision: DecisionRow | None = None
    awaiting_audio: dict[int, DecisionRow] = {}  # response turn → decision
    last_call_id: str | None = None
    with path.open(encoding="utf-8") as f:
        for raw in f:
            m = _TS.match(raw.rstrip("\n"))
            if not m:
                continue
            ts, _level, actor, msg = m.groups()
            if actor == "live":
                if msg.startswith("connecting model="):
                    connecting_at = _ts(ts)
                    data.live_model = msg.split("model=", 1)[1].split()[0]
                elif msg == "connected" and connecting_at is not None:
                    connected_at = _ts(ts)
                    data.connect_ms = (connected_at - connecting_at).total_seconds() * 1000
                elif nl := _NEXT_LINE.search(msg):
                    eos = None if nl["eos"] == "-" else float(nl["eos"])
                    if nl["nudge"] == "True":
                        data.nudges += 1
                    open_calls[nl["id"]] = (int(nl["turn"]), eos)
                    last_call_id = nl["id"]
                elif tr := _TOOL_RESPONSE.search(msg):
                    if pending_decision is not None and tr["id"] == last_call_id:
                        awaiting_audio[int(tr["turn"])] = pending_decision
                        pending_decision = None
                    open_calls.pop(tr["id"], None)
                elif fa := _FIRST_AUDIO.search(msg):
                    d = awaiting_audio.pop(int(fa["turn"]), None)
                    if d is not None:
                        d.response_to_audio_ms = float(fa["ms"])
            elif actor == "brain":
                if dm := _DECISION.search(msg):
                    eos = open_calls.get(last_call_id or "", (0, None))[1]
                    row = DecisionRow(
                        interview=interview,
                        model=data.model,
                        question=f"q={dm['pos']}/{dm['total']}",
                        audio_s=float(dm["audio"]),
                        words=_int_or_none(dm["words"]),
                        check_ms=None if int(dm["check"]) < 0 else int(dm["check"]),
                        flow_ms=None if int(dm["flow"]) < 0 else int(dm["flow"]),
                        wait_ms=int(dm["parallel"]),
                        eos_to_tool_ms=eos,
                        response_to_audio_ms=None,
                        kind=dm["action"],
                        relevant=dm["relevant"] == "True",
                        deadline_hit=bool(dm["deadline"]),
                        guarded=(dm["was"] or "").strip(),
                        inputs=dm["input"] or "",
                        check_thought=_int_or_none(dm["tcheck"] or "-"),
                        flow_thought=_int_or_none(dm["tflow"] or "-"),
                    )
                    if dm["deadline"]:
                        data.deadline_hits += 1
                    if not data.decisions and connected_at is not None:
                        data.first_decision_wall_ms = int(
                            (_ts(ts) - connected_at).total_seconds() * 1000
                        )
                    data.decisions.append(row)
                    pending_decision = row
                elif sm := _STATE.search(msg):
                    data.status = sm["dst"]
            elif actor == "lm":
                if st := _LM_START.search(msg):
                    if not data.model:
                        data.model = st["model"]
                    call = LmCall(st["name"], st["model"], int(st["attempt"]))
                    am = re.search(r"audio=([\d.]+)s", msg)
                    call.audio_s = float(am.group(1)) if am else 0.0
                    if int(st["attempt"]) > 1:
                        data.retries += 1
                    data.calls.append(call)
                elif ok := _LM_OK.search(msg):
                    for c in reversed(data.calls):
                        if c.name == ok["name"] and c.ms is None:
                            c.ms, c.ok = int(ok["ms"]), True
                            break
                elif fl := _LM_FAIL.search(msg):
                    for c in reversed(data.calls):
                        if c.name == fl["name"] and c.ms is None:
                            c.ms, c.ok, c.error = int(fl["ms"]), False, fl["err"]
                            break
                    data.failures += 1
                elif wm := _WARM.search(msg):
                    data.warm_up_ms = int(wm["ms"])
    for d in data.decisions:
        d.model = data.model
    if data.decisions:
        data.decisions[0].first_of_interview = True
    return data


def load_summaries(directory: Path) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for p in sorted(directory.glob("*.summary.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        d["_file"] = p.name
        out.append(d)
    return out


# ---- statistics -----------------------------------------------------------------------------


def percentile(xs: list[float], q: float) -> float:
    """Nearest-rank percentile on a sorted copy (same convention as app.timings)."""
    if not xs:
        return math.nan
    s = sorted(xs)
    return s[min(len(s) - 1, int(round(q * (len(s) - 1))))]


def dist(xs: list[float]) -> dict[str, float | int]:
    if not xs:
        return {"n": 0}
    return {
        "n": len(xs),
        "avg": round(statistics.fmean(xs)),
        "p50": round(percentile(xs, 0.5)),
        "p90": round(percentile(xs, 0.9)),
        "max": round(max(xs)),
    }


def pearson(xs: list[float], ys: list[float]) -> float | None:
    if len(xs) != len(ys) or len(xs) < 3:
        return None
    mx, my = statistics.fmean(xs), statistics.fmean(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    if sxx == 0 or syy == 0:
        return None
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True))
    return sxy / math.sqrt(sxx * syy)


def _fmt(st: dict[str, float | int]) -> str:
    if not st.get("n"):
        return "n=0"
    return f"n={st['n']} avg={st['avg']} p50={st['p50']} p90={st['p90']} max={st['max']}"


def _ms(v: float | int | None) -> str:
    return "-" if v is None else f"{v:.0f}"


def _r(v: float | None) -> str:
    return "-" if v is None else f"{v:.2f}"


# ---- report ---------------------------------------------------------------------------------


def decision_table(rows: list[DecisionRow]) -> list[str]:
    lines = [
        "| interview | model | q | audio s | words | Check ms | Flow ms | wait ms | eos→tool ms "
        "| resp→audio ms | perceived ms | Check thought tok | Flow thought tok | kind | flags |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for d in rows:
        flags = " ".join(
            x
            for x in (
                "deadline" if d.deadline_hit else "",
                "first" if d.first_of_interview else "",
                "" if d.relevant else "irrelevant",
                d.guarded,
                d.inputs,
            )
            if x
        )
        lines.append(
            f"| {d.interview} | {d.model or '-'} | {d.question} | {d.audio_s:.1f} | "
            f"{'-' if d.words is None else d.words} | {_ms(d.check_ms)} | {_ms(d.flow_ms)} | "
            f"{d.wait_ms} | {_ms(d.eos_to_tool_ms)} | {_ms(d.response_to_audio_ms)} | "
            f"{d.perceived_ms:.0f} | {_ms(d.check_thought)} | {_ms(d.flow_thought)} | "
            f"{d.kind} | {flags} |"
        )
    return lines


def build_report(directory: Path) -> str:
    logs = [parse_log(p) for p in sorted(directory.glob("*.log"))]
    summaries = load_summaries(directory)
    rows = [d for lg in logs for d in lg.decisions]
    out: list[str] = [f"# Latency baseline from `{directory}`", ""]
    out.append(
        f"{len(logs)} log files, {len(summaries)} summaries, {len(rows)} Brain decisions "
        f"({sum(1 for lg in logs if lg.status == 'COMPLETE')} complete interviews)."
    )
    out.append("")

    out.append("## Interviews")
    out.append("")
    out.append(
        "| interview | status | LM model | Live connect ms | decisions | wait p50 ms | "
        "retries | failures | deadline hits | connect→first decision s |"
    )
    out.append("|---|---|---|---|---|---|---|---|---|---|")
    for lg in logs:
        waits = [float(d.wait_ms) for d in lg.decisions]
        wait_p50 = _ms(percentile(waits, 0.5)) if waits else "-"
        to_first = lg.first_decision_wall_ms
        to_first_s = "-" if to_first is None else f"{to_first / 1000:.0f}"
        out.append(
            f"| {lg.interview} | {lg.status or '-'} | {lg.model or '-'} | {_ms(lg.connect_ms)} | "
            f"{len(lg.decisions)} | {wait_p50} | {lg.retries} | "
            f"{lg.failures} | {lg.deadline_hits} | {to_first_s} |"
        )
    out.append("")

    out.append("## Per-decision table")
    out.append("")
    out.append(
        "`wait` = Check ∥ Flow wall time (what the Brain blocks on); `perceived` = eos→tool + "
        "wait + resp→audio (the silence the candidate hears)."
    )
    out.append("")
    out.extend(decision_table(rows))
    out.append("")

    out.append("## Distributions (ms)")
    out.append("")
    by_model: dict[str, list[DecisionRow]] = {}
    for d in rows:
        by_model.setdefault(d.model or "unknown", []).append(d)
    groups = [("all", rows)] + sorted(by_model.items())
    out.append("| group | metric | n | avg | p50 | p90 | max |")
    out.append("|---|---|---|---|---|---|---|")
    for name, rs in groups:
        metrics: list[tuple[str, list[float]]] = [
            ("wait (Check ∥ Flow)", [float(d.wait_ms) for d in rs]),
            ("Check", [float(d.check_ms) for d in rs if d.check_ms is not None]),
            ("Flow", [float(d.flow_ms) for d in rs if d.flow_ms is not None]),
            ("eos→tool", [d.eos_to_tool_ms for d in rs if d.eos_to_tool_ms is not None]),
            ("resp→audio", [d.response_to_audio_ms for d in rs if d.response_to_audio_ms]),
            ("perceived", [d.perceived_ms for d in rs]),
            ("audio s", [d.audio_s for d in rs]),
        ]
        for metric, xs in metrics:
            st = dist(xs)
            if not st.get("n"):
                continue
            out.append(
                f"| {name} | {metric} | {st['n']} | {st['avg']} | {st['p50']} | {st['p90']} | "
                f"{st['max']} |"
            )
    out.append("")

    out.append("## Correlations")
    out.append("")
    waits = [float(d.wait_ms) for d in rows]
    audio = [d.audio_s for d in rows]
    wrows = [d for d in rows if d.words is not None]
    r_audio = pearson(waits, audio)
    r_words = pearson([float(d.wait_ms) for d in wrows], [float(d.words or 0) for d in wrows])
    out.append(f"- wait vs audio seconds: r = {_r(r_audio)} (n={len(rows)})")
    out.append(f"- wait vs transcript words: r = {_r(r_words)} (n={len(wrows)})")
    secs_per_audio = [d.wait_ms / d.audio_s for d in rows if d.audio_s > 0]
    if secs_per_audio:
        out.append(
            f"- wait per audio second: p50 {percentile(secs_per_audio, 0.5):.0f} ms/s, "
            f"max {max(secs_per_audio):.0f} ms/s"
        )
    out.append("")

    out.append("## Other model calls")
    out.append("")
    calls = [c for lg in logs for c in lg.calls if c.ok]
    for name in ("GradeOutput", "AnalysisOutput"):
        xs = [float(c.ms or 0) for c in calls if c.name == name]
        if xs:
            out.append(f"- {name}: {_fmt(dist(xs))}")
    out.append("")

    out.append("## Live, warm-up and first-call effects")
    out.append("")
    connects = [lg.connect_ms for lg in logs if lg.connect_ms is not None]
    out.append(f"- Live connect: {_fmt(dist(connects))}")
    warm = [lg for lg in logs if lg.warm_up_ms is not None]
    out.append(
        f"- warm-up lines inside interview logs: {len(warm)} (the startup warm-up runs outside any "
        "interview context, so it does not appear here; see the server log)"
    )
    firsts = [lg.decisions[0] for lg in logs if lg.decisions]
    rest = [d for lg in logs for d in lg.decisions[1:]]
    if firsts and rest:
        p_first = percentile([float(d.wait_ms) for d in firsts], 0.5)
        p_rest = percentile([float(d.wait_ms) for d in rest], 0.5)
        out.append(
            f"- first decision of each interview: wait p50 {p_first:.0f} ms (n={len(firsts)}) "
            f"vs later decisions p50 {p_rest:.0f} ms (n={len(rest)})"
        )
    out.append(
        f"- deadline hits: {sum(lg.deadline_hits for lg in logs)}; "
        f"retries: {sum(lg.retries for lg in logs)}; "
        f"failed attempts: {sum(lg.failures for lg in logs)}; "
        f"nudges: {sum(lg.nudges for lg in logs)}"
    )
    out.append("")

    if summaries:
        out.append("## Summary JSON cross-check")
        out.append("")
        out.append(
            "| file | status | decisions | brain wait p50 | p90 | check p50 | flow p50 | grade p50 "
            "| analysis ms | eos→tool p50 | resp→audio p50 | check thought avg "
            "| thinking budget | flow mode | VAD ms | re-judges |"
        )
        out.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
        for s in summaries:
            bw, ck, fl, gr = (
                s.get(k, {}) for k in ("brain_wait_ms", "check_ms", "flow_ms", "grade_ms")
            )
            eo, ra = s.get("eos_to_tool_ms", {}), s.get("response_to_audio_ms", {})
            cfg = s.get("config", {})  # AMI-26: present in summaries written after 2026-10-23
            out.append(
                f"| {s['_file']} | {s.get('status', '-')} | {s.get('decisions', 0)} | "
                f"{bw.get('median', '-')} | {bw.get('p90', '-')} | {ck.get('median', '-')} | "
                f"{fl.get('median', '-')} | {gr.get('median', '-')} | "
                f"{s.get('analysis_ms', '-')} | "
                f"{eo.get('median', '-')} | {ra.get('median', '-')} | "
                f"{s.get('check_thought_tokens', {}).get('avg', '-')} | "
                f"{cfg.get('live_thinking_budget', '-')} | {cfg.get('flow_mode', '-')} | "
                f"{cfg.get('vad_silence_ms', '-')} | {s.get('rejudges', '-')} |"
            )
        out.append("")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0] if __doc__ else "")
    ap.add_argument("--dir", type=Path, default=DEFAULT_DIR, help="interview log directory")
    args = ap.parse_args(argv)
    if not args.dir.is_dir():
        print(f"no such directory: {args.dir}", file=sys.stderr)
        return 1
    print(build_report(args.dir))
    return 0


if __name__ == "__main__":
    sys.exit(main())
