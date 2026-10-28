"""Replay the Flow prompt (FLOW_PROMPT, default flow-v4.1) on recorded interviews (task C, AMI-30).

    python -m scripts.flow_replay --name Hussain -n 2 logs/interviews/<file>.log [...]
    make flow-replay LOGS="logs/interviews/a.log logs/interviews/b.log" ARGS="--name Hussain"

For each interview log it rebuilds the conversation from the spoken `say` events and Live's
`heard user` transcripts, then reconstructs what the design (docs/interview-stages.md) would
have known at each transition: the candidate profile (intro-v1 on the intro answers; in logs
from banks without an intro block, the "about-you" question plays the intro) and one check-v3
note per answer. It renders the FLOW_PROMPT prompt (v4 or v4.1) for every transition with the
current code, calls the model N times, and prints a table: question, the line spoken in the
log, the new lines, and the detail each new line anchored to ("none" when it used nothing the
candidate said). Real model calls through app.lm.client (429 backoff on the same model), owner
only (ALLOW_REAL_MODEL_CALLS=1); no product state.
"""

from __future__ import annotations

import argparse
import ast
import asyncio
import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parents[1]
SAMPLES = BACKEND / "samples"

os.environ.setdefault("FLOW_PROMPT", "v4.1")
os.environ.setdefault("CHECK_PROMPT", "v3")

from app.brain import anchor_overlap, first_name, strip_greeting  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.lm.check import run_check_input  # noqa: E402
from app.lm.client import LMError  # noqa: E402
from app.lm.flow import enforce_ack_limit, run_flow_input  # noqa: E402
from app.lm.intro import run_intro_check  # noqa: E402
from app.log import setup_logging  # noqa: E402
from app.models import CandidateProfile, Question, QuestionBank, load_bank  # noqa: E402

SAY = re.compile(r"→ (\{'event': 'say'.*\})\s*$")
HEARD = re.compile(r'heard user: "(.*)"\s*$')
INTRO_LIKE = {"about-you"}  # a v1 bank's first question that the design's intro replaces


@dataclass
class Round:
    prompt: str  # the interviewer line the answers respond to
    answers: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return " ".join(a.strip() for a in self.answers if a.strip())


@dataclass
class Block:
    kind: str  # greeting | question
    line: str  # the spoken line that opened the block
    rounds: list[Round] = field(default_factory=list)

    @property
    def answer(self) -> str:
        return " ".join(r.text for r in self.rounds if r.text)


def parse_log(path: Path) -> list[Block]:
    """Spoken interviewer lines (not redelivered, not empty, consecutive duplicates dropped:
    a re-judged line is sent twice) and the candidate's transcripts, grouped by question."""
    blocks: list[Block] = []
    last = ""
    for raw in path.read_text(errors="replace").splitlines():
        m = SAY.search(raw)
        if m:
            try:
                ev = ast.literal_eval(m.group(1))
            except (ValueError, SyntaxError):
                continue
            text = str(ev.get("text") or "").strip()
            kind = str(ev.get("kind") or "question")
            if not text or ev.get("redelivered") or kind in ("empty", "nudge") or text == last:
                continue
            last = text
            if kind == "closing":
                break
            if kind in ("greeting", "question"):
                blocks.append(Block(kind, text, [Round(text)]))
            elif blocks:  # follow_up | clarify | intro
                blocks[-1].rounds.append(Round(text))
            continue
        h = HEARD.search(raw)
        if h and blocks:
            blocks[-1].rounds[-1].answers.append(h.group(1))
    return blocks


def find_bank(blocks: list[Block]) -> QuestionBank:
    greeting = blocks[0].line if blocks else ""
    for f in sorted(SAMPLES.glob("*bank*.json")):
        bank = load_bank(f)
        if bank.greeting and greeting.startswith(bank.greeting.split("{")[0].strip()):
            return bank
    raise SystemExit(f"no sample bank matches the greeting {greeting[:60]!r}")


@dataclass
class Row:
    log: str
    question: str
    spoken: str
    new: list[str]
    anchored: list[str]
    name_given: bool


def _cell(s: str) -> str:
    return " ".join(s.split()).replace("|", "\\|")


async def replay(path: Path, name: str | None, n: int) -> tuple[list[Row], dict[str, Any]]:
    blocks = parse_log(path)
    bank = find_bank(blocks)
    qs = list(bank.questions)
    intro_from_q1 = bool(qs) and qs[0].id in INTRO_LIKE
    if not intro_from_q1:
        raise SystemExit(f"{path.name}: no intro to reconstruct (first question {qs[0].id})")
    intro, q_blocks = blocks[0], blocks[1:]
    questions = qs[1:]  # the design's question stage (v2 numbering)
    first = first_name(name)
    profile = CandidateProfile(name=first, name_source="account" if first else None)
    intro.rounds[0].prompt = strip_greeting(intro.line, qs[0].text)
    lines_since_name = 0 if first else 10**6  # the opening says the name
    asked: list[str] = []
    # ---- the intro: profile from intro-v1, one round at a time
    for i, r in enumerate(intro.rounds):
        asked.append(r.prompt)
        if i > 0:
            lines_since_name += 1
        if not r.text:
            continue
        out, _ = await run_intro_check(
            bank.title, first, profile.lines(), r.prompt, max(0, 2 - i), r.text
        )
        profile = profile.merged(out.profile.as_profile())
    notes: list[tuple[int, str, list[str]]] = []  # (position, question id, notes)
    rows: list[Row] = []
    current: Block = intro
    current_asked = intro.rounds[0].prompt
    for k, block in enumerate(q_blocks):
        if k >= len(questions):
            break
        nxt: Question = questions[k]
        allowed = bool(first) and lines_since_name >= max(1, get_settings().NAME_EVERY_N_LINES - 1)
        note_lines = [f"- Q{p} ({qid}): " + " ".join(ns) for p, qid, ns in notes if ns]
        latest = current.answer
        new: list[str] = []
        anchors: list[str] = []
        for _ in range(n):
            try:
                out_f, _t, _u = await run_flow_input(
                    bank.title,
                    asked,
                    [],
                    current_asked,
                    b"",
                    nxt.text,
                    latest,
                    input_mode="text",
                    name=first if allowed else None,
                    profile_lines=profile.lines(),
                    note_lines=note_lines,
                    latest_answer=latest,
                )
                line, _note = enforce_ack_limit(out_f.say, max_words=3)
            except LMError as e:
                line = f"(model error: {e})"
            new.append(line)
            context = " ".join([*profile.lines(), *note_lines, latest])
            words = anchor_overlap(line, context, nxt.text)
            anchors.append(", ".join(words) if words else "none")
        label = f"Q{k + 1} {nxt.id}" + (" (from the intro)" if current is intro else "")
        rows.append(Row(path.name, label, block.line, new, anchors, allowed))
        if first and re.search(rf"\b{re.escape(first)}\b", new[0], re.IGNORECASE):
            lines_since_name = 0
        else:
            lines_since_name += 1
        # ---- this question's answers: check-v3 notes, as the Brain would have stored them
        asked.append(block.line)
        followups: list[str] = []
        q_notes: list[str] = []
        for i, r in enumerate(block.rounds):
            if i > 0:
                asked.append(r.prompt)
                followups.append(r.prompt)
                lines_since_name += 1
            if not r.text:
                continue
            all_notes = [f"- Q{p} ({qid}): {x}" for p, qid, ns in notes for x in ns]
            all_notes += [f"- Q{k + 1} ({nxt.id}): {x}" for x in q_notes]
            try:
                out_c, _t, _u = await run_check_input(
                    nxt,
                    block.line,
                    followups[:-1] if i > 0 else [],
                    b"",
                    r.text,
                    input_mode="text",
                    profile_lines=profile.lines(),
                    note_lines=all_notes,
                )
                if out_c.note.strip():
                    q_notes.append(out_c.note.strip())
            except LMError:
                pass
        notes.append((k + 1, nxt.id, q_notes))
        current, current_asked = block, block.line
    context_info = {
        "log": path.name,
        "bank": bank.title,
        "profile": {k: v for k, v in profile.model_dump(exclude_none=True).items() if v},
        "notes": {f"Q{p} {qid}": ns for p, qid, ns in notes},
    }
    return rows, context_info


def table(rows: list[Row], n: int) -> str:
    head = ["log", "question", "line spoken in the log"]
    head += [f"new line (run {i + 1})" for i in range(n)]
    head += ["anchored detail"]
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for r in rows:
        anchors = " / ".join(f"run {i + 1}: {a}" for i, a in enumerate(r.anchored))
        cells = [r.log.split("_", 1)[-1].removesuffix(".log"), r.question, _cell(r.spoken)]
        cells += [_cell(x) for x in r.new] + [_cell(anchors)]
        out.append("| " + " | ".join(cells) + " |")
    return "\n".join(out)


REFUSAL = "make flow-replay makes real Gemini Flash calls"


async def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("logs", nargs="+", type=Path)
    ap.add_argument("--name", default=None, help="account name to replay with (never a transcript)")
    ap.add_argument("-n", type=int, default=2, help="new lines per transition")
    ap.add_argument("--out", type=Path, default=None, help="also write rows + context as JSON")
    ap.add_argument("--log-level", default="WARNING")
    args = ap.parse_args(argv)
    if not get_settings().ALLOW_REAL_MODEL_CALLS:
        print(f"{REFUSAL}: set ALLOW_REAL_MODEL_CALLS=1 (owner only) to run it", file=sys.stderr)
        return 1
    setup_logging(args.log_level)
    all_rows: list[Row] = []
    contexts: list[dict[str, Any]] = []
    for path in args.logs:
        rows, ctx = await replay(path, args.name, args.n)
        all_rows += rows
        contexts.append(ctx)
    for ctx in contexts:
        print(f"### {ctx['log']}: reconstructed context")
        print("profile: " + json.dumps(ctx["profile"]))
        for q, ns in ctx["notes"].items():
            print(f"notes {q}: " + (" | ".join(ns) if ns else "(none)"))
        print()
    print(table(all_rows, args.n))
    if args.out:
        args.out.write_text(
            json.dumps({"rows": [r.__dict__ for r in all_rows], "context": contexts}, indent=1)
        )
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
