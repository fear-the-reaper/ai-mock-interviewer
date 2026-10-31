"""One DEBUG log file per interview, so each run can be dissected afterwards.

The session wiring (`routes/_session.py`), the mic client and the CLI enter `interview_log()`;
every task created inside inherits the `current_interview_id` contextvar, so the file handler's
filter routes exactly that interview's records (bridge, Brain, grading tasks, lm calls) to

    <LOG_DIR>/interviews/<YYYY-MM-DD>T<HH-MM-SS>_<interview_id>.log

plus `<same>.summary.json` (timings) and `<same>.report.json` (the final report) at the end.
AMI-56: the browser's own log of the session is `<same>.client.log` (app/clientlog.py). Whichever
file comes first fixes the stem; the other reuses it (`find_stem`).
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from pathlib import Path
from typing import Any

from app.config import get_settings
from app.log import DefaultActor, formatter, get_logger

BACKEND_DIR = Path(__file__).resolve().parents[1]
current_interview_id: ContextVar[str | None] = ContextVar("current_interview_id", default=None)
_current_log: ContextVar[InterviewLog | None] = ContextVar("current_interview_log", default=None)
log = get_logger("log")


class _ForInterview(logging.Filter):
    """Pass records produced inside this interview's context. DEBUG is kept only from our own
    `app.*` loggers: third-party DEBUG (websockets wire frames, which include the Authorization
    header; httpx; google-auth) stays out of the file."""

    def __init__(self, interview_id: str) -> None:
        super().__init__()
        self.interview_id = interview_id

    def filter(self, record: logging.LogRecord) -> bool:
        if current_interview_id.get() != self.interview_id:
            return False
        return record.levelno >= logging.INFO or record.name.startswith("app.")


def find_stem(directory: Path, interview_id: str) -> str | None:
    """The stem already used for this interview's files (its server log or its client log), the
    newest if there are several; None before either exists."""
    found = sorted(
        {p.name.split(".", 1)[0] for p in directory.glob(f"*_{interview_id}.*log")},
        reverse=True,
    )
    return found[0] if found else None


def new_stem(interview_id: str) -> str:
    return f"{datetime.now().strftime('%Y-%m-%dT%H-%M-%S')}_{interview_id}"


class InterviewLog:
    def __init__(self, interview_id: str, log_dir: Path) -> None:
        self.interview_id = interview_id
        self.dir = log_dir / "interviews"
        self.dir.mkdir(parents=True, exist_ok=True)
        # AMI-56: the page may have sent its client log before the socket opened.
        stem = find_stem(self.dir, interview_id) or new_stem(interview_id)
        base = self.dir / stem
        self.client_log_path = Path(f"{base}.client.log")
        self.path = base.with_suffix(".log")
        self.summary_path = Path(f"{base}.summary.json")
        self.report_path = Path(f"{base}.report.json")
        self.handler = logging.FileHandler(self.path, encoding="utf-8")
        self.handler.setLevel(logging.DEBUG)
        self.handler.addFilter(DefaultActor())
        self.handler.addFilter(_ForInterview(interview_id))
        self.handler.setFormatter(formatter())

    def write_summary(self, data: dict[str, Any]) -> Path:
        self.summary_path.write_text(json.dumps(data, indent=2, default=str))
        return self.summary_path

    def write_report(self, data: dict[str, Any]) -> Path:
        self.report_path.write_text(json.dumps(data, indent=2, default=str))
        return self.report_path


def log_dir() -> Path:
    p = Path(get_settings().LOG_DIR)
    return p if p.is_absolute() else BACKEND_DIR / p


def current() -> InterviewLog | None:
    """The InterviewLog of the interview running in this task's context, if any."""
    return _current_log.get()


@contextmanager
def interview_log(interview_id: str) -> Iterator[InterviewLog | None]:
    """Tag this context with the interview id and, unless INTERVIEW_LOGS=0, open its file."""
    token = current_interview_id.set(interview_id)
    ilog: InterviewLog | None = None
    if get_settings().INTERVIEW_LOGS:
        ilog = InterviewLog(interview_id, log_dir())
        logging.getLogger().addHandler(ilog.handler)
        log.info("interview=%s log file %s", interview_id, ilog.path)
    token2 = _current_log.set(ilog)
    try:
        yield ilog
    finally:
        if ilog is not None:
            log.info(
                "interview=%s log closed %s (summary %s)",
                interview_id,
                ilog.path.name,
                ilog.summary_path.name,
            )
            logging.getLogger().removeHandler(ilog.handler)
            ilog.handler.close()
        _current_log.reset(token2)
        current_interview_id.reset(token)
