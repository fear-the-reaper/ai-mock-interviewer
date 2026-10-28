"""Timings of one interview: what the candidate waited for and how long each model call took.

Filled by the Brain (decisions, grading, analysis) and the InterviewLoop (bridge turns,
re-deliveries); summarised at the end into a log block, the `timings` client event and the
per-interview summary JSON. The CLI's timing table uses the same rows.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Decision:
    question_id: str
    action: str
    parallel_ms: int  # what the candidate waits for: Check ∥ Flow wall time
    check_ms: int | None
    flow_ms: int | None
    audio_s: float
    words: int | None
    check_failed: bool = False
    flow_failed: bool = False  # after retries
    flow_timed_out: bool = False  # cut by the decision deadline
    deadline_hit: bool = False
    check_input: str | None = None  # "text" | "audio" (AMI-25)
    flow_input: str | None = None  # "text" | "audio" | "precomputed"
    # AMI-27: decided but never spoken, replaced by a re-judge of the full (split) answer.
    discarded: bool = False
    # AMI-26: token usage of this decision's Check and Flow calls (None if not reported).
    check_prompt_tokens: int | None = None
    check_thought_tokens: int | None = None
    flow_thought_tokens: int | None = None
    # AMI-30: "intro" or "questions"; for a spoken transition, whether Flow's line used a detail
    # from the profile or the notes (content-word overlap) and which words matched.
    stage: str = "questions"
    anchored: bool | None = None
    anchor_words: list[str] = field(default_factory=list)
    line: str = ""


def _stats(xs: list[float]) -> dict[str, float | int]:
    if not xs:
        return {"n": 0}
    s = sorted(xs)
    p90 = s[min(len(s) - 1, int(round(0.9 * (len(s) - 1))))]
    return {
        "n": len(s),
        "avg": round(statistics.fmean(s)),
        "median": round(statistics.median(s)),
        "p90": round(p90),
        "max": round(s[-1]),
    }


def _count(xs: list[str | None]) -> dict[str, int]:
    out: dict[str, int] = {}
    for x in xs:
        if x is not None:
            out[x] = out.get(x, 0) + 1
    return out


def _fmt_stats(st: dict[str, Any]) -> str:
    if not st.get("n"):
        return "n=0"
    return (
        f"avg={st['avg']}ms median={st['median']}ms p90={st['p90']}ms max={st['max']}ms n={st['n']}"
    )


def _fmt_tok(st: dict[str, Any]) -> str:
    if not st.get("n"):
        return "n=0"
    return f"avg={st['avg']} median={st['median']} max={st['max']} n={st['n']}"


@dataclass
class Timings:
    decisions: list[Decision] = field(default_factory=list)
    grades: list[tuple[str, int]] = field(default_factory=list)  # (question_id, ms)
    grade_failures: int = 0
    analysis_ms: int | None = None
    turns: list[dict[str, Any]] = field(default_factory=list)  # bridge turn_log entries
    redeliveries: int = 0  # pending line sent again with the real text
    duplicates_silenced: int = 0  # duplicate next_line answered with an empty say
    rejudges: int = 0  # AMI-27: a split answer judged again whole, replacing an unspoken line
    line_reprompts: int = 0  # BUGS.md #8: "Call next_line now." sent for an unspoken line
    done_answering: int = 0  # AMI-40: "Done answering" presses that ended a turn early
    lines_given_up: int = 0  # BUGS.md #8: a line never spoken after the re-prompts
    questions: list[dict[str, Any]] = field(default_factory=list)  # per-question rows
    wall_ms: int | None = None
    # AMI-30: stage entry offsets (ms from the start), filled profile fields, rate limits.
    stages: dict[str, int] = field(default_factory=dict)
    profile_fields: list[str] = field(default_factory=list)
    rate_limits: dict[str, int] = field(default_factory=dict)
    echo_transcripts: int = 0  # BUGS.md #6: answers whose transcript echoed the interviewer
    # BUGS.md #14: turns whose whole transcript echoed the interviewer's line (not an answer),
    # and lines delivered again because such an echo had cut them off
    echo_only_turns: int = 0
    echo_redeliveries: int = 0
    # BUGS.md #15: the analysis input's size, whether it failed in the call, and the outcome of
    # the one retry after the call ({"ok": bool, "ms": int | None}; None when not needed).
    analysis_input: dict[str, Any] = field(default_factory=dict)
    analysis_failed: bool = False
    analysis_retry: dict[str, Any] | None = None

    # ---- CLI table rows ---------------------------------------------------------
    def rows(self) -> list[tuple[str, str, int]]:
        rows: list[tuple[str, str, int]] = []
        for d in self.decisions:
            if d.check_ms is not None:
                rows.append(("check", d.question_id, d.check_ms))
            if d.flow_ms is not None:
                rows.append(("flow", d.question_id, d.flow_ms))
        rows.extend(("grade", q, ms) for q, ms in self.grades)
        if self.analysis_ms is not None:
            rows.append(("analyze", "-", self.analysis_ms))
        return rows

    # ---- summary ------------------------------------------------------------------
    def summary(self) -> dict[str, Any]:
        d = self.decisions
        waits = [x.parallel_ms for x in d]
        checks = [x.check_ms for x in d if x.check_ms is not None and x.check_ms >= 0]
        flows = [x.flow_ms for x in d if x.flow_ms is not None and x.flow_ms >= 0]
        eos = [t["eos_to_tool_ms"] for t in self.turns if t.get("eos_to_tool_ms") is not None]
        holds = [float(t["hold_ms"]) for t in self.turns if t.get("hold_ms") is not None]
        r2a = [
            t["response_to_audio_ms"]
            for t in self.turns
            if t.get("response_to_audio_ms") is not None
        ]
        fid = [t["fidelity"] for t in self.turns if t.get("fidelity") is not None]

        def tok(xs: list[int | None]) -> dict[str, float | int]:
            return _stats([float(x) for x in xs if x is not None])

        return {
            "decisions": len(d),
            "brain_wait_ms": _stats([float(w) for w in waits]),  # Check ∥ Flow, candidate waits
            "check_ms": _stats([float(c) for c in checks]),
            "flow_ms": _stats([float(f) for f in flows]),
            # AMI-26: what the live-path thinking budget controls
            "check_thought_tokens": tok([x.check_thought_tokens for x in d]),
            "check_prompt_tokens": tok([x.check_prompt_tokens for x in d]),
            "flow_thought_tokens": tok([x.flow_thought_tokens for x in d]),
            "flow_failures": sum(x.flow_failed for x in d),
            "flow_deadline_hits": sum(x.flow_timed_out for x in d),
            "check_failures": sum(x.check_failed for x in d),
            "grade_ms": _stats([float(ms) for _, ms in self.grades]),
            "grade_failures": self.grade_failures,
            "analysis_ms": self.analysis_ms,
            "analysis_input": dict(self.analysis_input),
            "analysis_failed": self.analysis_failed,
            "analysis_retry": self.analysis_retry,
            "eos_to_tool_ms": _stats([float(e) for e in eos]),  # Live's end-of-speech → call
            # AMI-31: how long the line's first audio waited for Live's transcript, per line
            "gate_hold_ms": _stats(holds),
            "gated_drops": sum(t.get("gate") == "drop" for t in self.turns),
            "response_to_audio_ms": _stats([float(r) for r in r2a]),  # THINKING→SAYING
            "audio_s_per_decision": round(statistics.fmean([x.audio_s for x in d]), 1) if d else 0,
            "off_script_turns": sum(bool(t.get("off_script")) for t in self.turns),
            "interrupted_turns": sum(bool(t.get("interrupted")) for t in self.turns),
            "fidelity_min": round(min(fid), 2) if fid else None,
            "fidelity_avg": round(statistics.fmean(fid), 2) if fid else None,
            "redeliveries": self.redeliveries,
            "duplicates_silenced": self.duplicates_silenced,
            "rejudges": self.rejudges,
            "line_reprompts": self.line_reprompts,
            "done_answering": self.done_answering,
            "lines_given_up": self.lines_given_up,
            "discarded_decisions": sum(x.discarded for x in d),
            "inputs": {
                "check": _count([x.check_input for x in d]),
                "flow": _count([x.flow_input for x in d]),
            },
            "turns": len(self.turns),
            "wall_ms": self.wall_ms,
            "questions": list(self.questions),
            "stages": dict(self.stages),
            "profile_fields": list(self.profile_fields),
            "transitions": [
                {
                    "question_id": x.question_id,
                    "stage": x.stage,
                    "anchored": x.anchored,
                    "anchor_words": x.anchor_words,
                    "line": x.line,
                }
                for x in d
                if x.anchored is not None and not x.discarded
            ],
            "echo_transcripts": self.echo_transcripts,
            "echo_only_turns": self.echo_only_turns,
            "echo_redeliveries": self.echo_redeliveries,
            "rate_limited_429": self.rate_limits.get("rate_limited_429", 0),
            "fallback_model_calls": self.rate_limits.get("fallback_model_calls", 0),
            "fallback_model_ok": self.rate_limits.get("fallback_model_ok", 0),
        }

    def format_block(self) -> str:
        s = self.summary()
        lines = [
            f"decisions={s['decisions']} turns={s['turns']} wall={s['wall_ms']}ms",
            f"brain wait (Check ∥ Flow, candidate waits): {_fmt_stats(s['brain_wait_ms'])}",
            f"check: {_fmt_stats(s['check_ms'])} failures={s['check_failures']}",
            f"flow: {_fmt_stats(s['flow_ms'])} failures={s['flow_failures']} "
            f"deadline_hits={s['flow_deadline_hits']}",
            f"grade: {_fmt_stats(s['grade_ms'])} failures={s['grade_failures']}",
            f"analysis: {s['analysis_ms']}ms input={s['analysis_input']} "
            f"failed={s['analysis_failed']} retry={s['analysis_retry']}",
            f"live eos→tool_call: {_fmt_stats(s['eos_to_tool_ms'])}",
            f"gate hold (transcript check): {_fmt_stats(s['gate_hold_ms'])}; "
            f"gated_drops={s['gated_drops']}",
            f"tool_response→first audio: {_fmt_stats(s['response_to_audio_ms'])}",
            f"audio per decision: {s['audio_s_per_decision']}s; off_script={s['off_script_turns']} "
            f"interrupted={s['interrupted_turns']} redeliveries={s['redeliveries']} "
            f"duplicates_silenced={s['duplicates_silenced']} rejudges={s['rejudges']} "
            f"line_reprompts={s['line_reprompts']} lines_given_up={s['lines_given_up']} "
            f"done_answering={s['done_answering']} echo_only_turns={s['echo_only_turns']} "
            f"echo_redeliveries={s['echo_redeliveries']} "
            f"fidelity min={s['fidelity_min']} avg={s['fidelity_avg']}",
            f"inputs: check={s['inputs']['check']} flow={s['inputs']['flow']}",
            f"thought tokens: check {_fmt_tok(s['check_thought_tokens'])} "
            f"flow {_fmt_tok(s['flow_thought_tokens'])}; "
            f"check prompt tokens {_fmt_tok(s['check_prompt_tokens'])}",
        ]
        if s["questions"]:
            lines.append(
                f"{'question':<18} {'decisions':>9} {'follow_ups':>10} "
                f"{'clarifies':>9} {'score':>6}"
            )
            for q in s["questions"]:
                lines.append(
                    f"{q['question_id']:<18} {q['decisions']:>9} {q['follow_ups']:>10} "
                    f"{q['clarifies']:>9} {str(q['score']):>6}"
                )
        return "\n".join(lines)

    def format_table(self) -> str:
        rows = self.rows()
        if self.wall_ms is not None:
            rows.append(("total wall", "-", self.wall_ms))
        lines = [f"{'step':<15} {'question':<18} {'ms':>7}"]
        lines += [f"{s:<15} {q:<18} {ms:>7}" for s, q, ms in rows]
        return "\n".join(lines)
