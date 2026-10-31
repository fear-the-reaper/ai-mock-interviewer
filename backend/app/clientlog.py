"""AMI-56: the browser's verbose log, stored on the server (`POST /api/client-logs`).

A flush from the page is sanitised and redacted here (the client never sends secrets either;
this is the second line), then appended to the session's `<stem>.client.log` beside the
interview's own log, or to a daily file under `LOG_DIR/client/`. Files stop at 5 MB. A small
in-memory sliding window limits requests per user, or per client IP for anonymous callers.
Contract: IMPLEMENTATION_PLAN.md, "POST /api/client-logs".
"""

from __future__ import annotations

import re
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.log import get_logger

log = get_logger("clog")

MAX_BYTES, MAX_LINES = 128 * 1024, 500
ANON_MAX_BYTES, ANON_MAX_LINES = 32 * 1024, 100
PER_MINUTE, ANON_PER_MINUTE = 30, 10
FILE_CAP = 5 * 1024 * 1024
MSG_MAX, ROUTE_MAX, UA_MAX = 2000, 200, 200
LEVELS = {"debug": "DEBUG", "info": "INFO", "warn": "WARN", "error": "ERROR"}
CAPPED = "--- capped at 5 MB: later lines are dropped\n"

_PAGE_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_AREA = re.compile(r"^[a-z0-9_-]{1,16}$")
# C0 and C1 controls and DEL; tab and newline are handled before.
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")
_NEWLINES = re.compile(r"\r\n|\r|\n| | ")
_REDACT: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+"), "Bearer [redacted]"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]*"), "[redacted]"),
    (re.compile(r"\bsb_secret_[A-Za-z0-9_-]+"), "[redacted]"),
    (
        re.compile(r"(?i)\b((?:access_|refresh_)?token|password|apikey|api_key)=[^&\s\"']+"),
        r"\1=[redacted]",
    ),
    (
        re.compile(r"(?i)(\"(?:access_|refresh_)?token\"\s*:\s*\")[^\"]*"),
        r"\1[redacted]",
    ),
]


def redact(text: str) -> str:
    for pattern, repl in _REDACT:
        text = pattern.sub(repl, text)
    return text


def clean(text: Any, limit: int) -> str:
    """One line of stored text: str, capped, tabs to spaces, controls dropped, newlines to a
    continuation marker (so a message can't forge a header line), redacted."""
    s = str(text)
    if len(s) > limit:
        s = s[:limit] + "…[truncated]"
    s = _NEWLINES.sub("\n    | ", s.replace("\t", " "))
    s = "\n".join(_CONTROL.sub("", part) for part in s.split("\n"))
    return redact(s)


def valid_page_id(v: Any) -> str | None:
    return v if isinstance(v, str) and _PAGE_ID.match(v) else None


def format_line(item: Any) -> str:
    """`<t> +<ms>ms <LEVEL> [<area>] <msg>`; lenient: a bad field is coerced, not rejected."""
    if not isinstance(item, dict):
        item = {"msg": item}
    t = clean(item.get("t") or "-", 40).replace("\n", " ")
    ms = item.get("ms")
    since = f" +{int(ms)}ms" if isinstance(ms, int | float) and ms >= 0 else ""
    area = item.get("area")
    area = area if isinstance(area, str) and _AREA.match(area) else "page"
    level = LEVELS.get(str(item.get("level") or "").lower(), "INFO")
    return f"{t}{since} {level:<5} [{area}] {clean(item.get('msg', ''), MSG_MAX)}\n"


@dataclass
class Batch:
    page_id: str
    route: str
    lines: list[str]  # formatted, sanitised, redacted
    session_id: str | None


class RateLimiter:
    """At most `limit` requests per key in a 60 s sliding window."""

    def __init__(self, now: Callable[[], float] = time.monotonic) -> None:
        self._now = now
        self._hits: dict[str, deque[float]] = {}

    def allow(self, key: str, limit: int) -> float | None:
        """None if allowed (and counted); else the seconds until the next request is allowed."""
        now = self._now()
        hits = self._hits.setdefault(key, deque())
        while hits and hits[0] <= now - 60:
            hits.popleft()
        if len(hits) >= limit:
            return max(1.0, 60 - (now - hits[0]))
        hits.append(now)
        if len(self._hits) > 10_000:  # forget idle keys
            self._hits = {k: v for k, v in self._hits.items() if v and v[-1] > now - 60}
        return None


limiter = RateLimiter()
_capped: set[Path] = set()


def daily_path(root: Path, user: str | None) -> Path:
    day = datetime.now(UTC).strftime("%Y-%m-%d")
    return root / "client" / f"{day}_{user or 'anon'}.log"


def _is_capped(path: Path, size: int) -> bool:
    if path in _capped or size >= FILE_CAP:
        return True
    if size >= len(CAPPED):
        with path.open("rb") as f:
            f.seek(-len(CAPPED), 2)
            if f.read().decode("utf-8", "replace") == CAPPED:
                _capped.add(path)
                return True
    return False


def append(path: Path, header: str, lines: list[str]) -> int:
    """Append `header` and `lines` without passing FILE_CAP; returns the lines written (the
    rest are dropped behind one marker line). Blocking: call it in a thread."""
    path.parent.mkdir(parents=True, exist_ok=True)
    size = path.stat().st_size if path.exists() else 0
    if _is_capped(path, size):
        return 0
    room = FILE_CAP - size - len(header.encode()) - len(CAPPED)
    kept: list[str] = []
    for line in lines:
        n = len(line.encode())
        if n > room:
            break
        kept.append(line)
        room -= n
    data = header + "".join(kept)
    if len(kept) < len(lines):
        data += CAPPED
        _capped.add(path)
        log.warning(
            "client log %s reached 5 MB: %d line(s) dropped", path.name, len(lines) - len(kept)
        )
    with path.open("a", encoding="utf-8") as f:
        f.write(data)
    return len(kept)
