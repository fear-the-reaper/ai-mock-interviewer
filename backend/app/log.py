"""Per-actor logging: every line is `time LEVEL [actor] message`."""

from __future__ import annotations

import logging
import os
import sys
from collections.abc import MutableMapping
from typing import Any

_FMT = "%(asctime)s.%(msecs)03d %(levelname)-5s [%(actor)-5s] %(message)s"
_DATEFMT = "%Y-%m-%d %H:%M:%S"


def formatter() -> logging.Formatter:
    return logging.Formatter(_FMT, datefmt=_DATEFMT)


class _Actor(logging.LoggerAdapter):
    def process(
        self, msg: Any, kwargs: MutableMapping[str, Any]
    ) -> tuple[Any, MutableMapping[str, Any]]:
        extra = dict(kwargs.get("extra") or {})
        extra["actor"] = (self.extra or {})["actor"]
        kwargs["extra"] = extra
        return msg, kwargs


class DefaultActor(logging.Filter):
    """Tag third-party records (google-genai, uvicorn), which lack `actor`, with the logger name."""

    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "actor"):
            record.actor = record.name.split(".")[0][:5]
        return True


_DefaultActor = DefaultActor  # old name


def setup_logging(level: str | None = None) -> None:
    """stderr at LOG_LEVEL; our `app.*` loggers stay at DEBUG so per-interview files
    (app/interview_log.py) can capture DEBUG lines while the terminal shows only INFO.

    AMI-59: third-party libraries log at INFO unless the terminal shows DEBUG. Their DEBUG
    records reached no output (the terminal shows INFO, the per-interview files keep DEBUG from
    `app.*` only), but making them cost CPU: aiortc builds one for every RTP packet each way
    whenever DEBUG is enabled. With LOG_LEVEL=DEBUG the root stays at DEBUG, as before."""
    h = logging.StreamHandler(sys.stderr)
    h.addFilter(DefaultActor())
    h.setFormatter(formatter())
    h.setLevel((level or os.environ.get("LOG_LEVEL", "INFO")).upper())
    root = logging.getLogger()
    root.handlers[:] = [h]
    root.setLevel(logging.DEBUG if h.level <= logging.DEBUG else logging.INFO)
    logging.getLogger("app").setLevel(logging.DEBUG)


def get_logger(actor: str) -> logging.LoggerAdapter:
    return _Actor(logging.getLogger(f"app.{actor}"), {"actor": actor})
