"""Run the current analysis (analyze-v6, AMI-45; `--version v5` or `v4` for the earlier ones)
once on a saved report, to check it on a real model without a live interview. Real Gemini
Flash call: owner only (CLAUDE.md rule 8).

    ALLOW_REAL_MODEL_CALLS=1 make analyze-replay REPORT=logs/interviews/<file>.report.json \
        ARGS="--name Sam --title 'General interview' \
              --previous <same interview, oldest first>.report.json \
              --others <other interviews, newest first>.report.json"

It reads the report's questions (asked text, grades, transcripts, metrics) and scores, gives the
earlier reports as history (their improvements with stable ids, as the call socket does), and
prints the analysis JSON, which quotes survived, which earlier improvement each new one
continues, and the delivery summary. Nothing is stored.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

from app.config import get_settings
from app.delivery import delivery_summary
from app.lm.analyze import run_analyze_timed
from app.log import setup_logging
from app.models import Report
from app.progress import (
    previous_attempt,
    prompt_attempts,
    prompt_earlier_sessions,
    prompt_other_sessions,
    prompt_previous_improvements,
)
from app.tracks import open_areas

REFUSAL = "make analyze-replay makes a real Gemini Flash call"


def _load(path: Path) -> Report:
    return Report.model_validate(json.loads(path.read_text()))


def _history(paths: list[Path], title: str, interview_id: int) -> list[dict[str, object]]:
    """Report files → history entries, as the call socket builds them from the database."""
    out: list[dict[str, object]] = []
    for p in paths:
        data = json.loads(p.read_text())
        row = {
            "id": data["interview_id"],
            "interview_id": interview_id,
            "ended_at": p.name[:19],  # the log file's time stamp
            "interview_snapshot": {"title": title},
        }
        out.append(previous_attempt(row, data))
    return out


async def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("report", type=Path)
    ap.add_argument("--persona", default="")
    ap.add_argument("--name", default=None, help="the candidate's first name")
    ap.add_argument("--title", default="Interview", help="the interview's title, for the history")
    ap.add_argument(
        "--previous",
        type=Path,
        nargs="*",
        default=[],
        help="earlier reports of the same interview, oldest first",
    )
    ap.add_argument(
        "--others",
        type=Path,
        nargs="*",
        default=[],
        help="reports of other interviews, newest first",
    )
    ap.add_argument("--version", default="v6", choices=["v6", "v5", "v4"])
    ap.add_argument("--log-level", default="WARNING")
    args = ap.parse_args(argv)
    if not get_settings().ALLOW_REAL_MODEL_CALLS:
        print(f"{REFUSAL}: set ALLOW_REAL_MODEL_CALLS=1 (owner only) to run it", file=sys.stderr)
        return 1
    os.environ["ANALYZE_PROMPT"] = args.version
    get_settings.cache_clear()
    setup_logging(args.log_level)
    report = _load(args.report)
    transcripts = [q.result.transcript for q in report.questions if q.result is not None]
    previous = _history(args.previous, args.title, 1)  # the same interview: id 1 here
    others = _history(args.others, "Other interview", 2)
    # v6: every earlier session, newest first (the call socket's input), and the open areas
    earlier = sorted([*previous, *others], key=lambda e: str(e["ended_at"]), reverse=True)
    analysis, t = await run_analyze_timed(
        report.questions,
        report.criteria,
        report.overall_score,
        spoken=True,
        candidate_name=args.name,
        persona=args.persona,
        previous_attempts=prompt_attempts(previous),
        criteria_names={cid: cid for cid in report.criteria},
        transcripts=transcripts,
        other_sessions=prompt_other_sessions(others),
        previous_improvements=prompt_previous_improvements(previous, others),
        session_id=report.interview_id,
        earlier_sessions=prompt_earlier_sessions(earlier, 1),  # type: ignore[arg-type]
        open_areas=open_areas(earlier),  # type: ignore[arg-type]
    )
    print(json.dumps(analysis.model_dump(mode="json"), indent=2, ensure_ascii=False))
    print(f"\nanalyze-{args.version} {t.ms} ms, model {t.model}")
    for i, imp in enumerate(analysis.improvements):
        print(
            f"improvement {i}: id={imp.id or '-'} continues={imp.continues} status={imp.status} "
            f"quote={'kept' if imp.quote else 'dropped/none'} steps={len(imp.steps)}"
        )
    judged = analysis.progress.addressed_previous_improvements
    print("earlier improvements judged:", [(a.id or a.text, a.addressed) for a in judged])
    print(
        "criterion notes:",
        sorted(analysis.criterion_notes),
        "question notes:",
        sorted(analysis.question_notes),
    )
    print("delivery:", json.dumps(delivery_summary(report.questions)))
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
