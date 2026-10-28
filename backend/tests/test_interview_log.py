"""Per-interview log files: contextvar routing, task inheritance, third-party DEBUG kept out."""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any

from app.config import get_settings
from app.interview_log import current, current_interview_id, interview_log, log_dir
from app.log import get_logger, setup_logging


def test_log_dir_relative_to_backend(monkeypatch: Any) -> None:
    monkeypatch.setenv("LOG_DIR", "logs")
    get_settings.cache_clear()
    assert log_dir() == Path(__file__).resolve().parents[1] / "logs"
    monkeypatch.setenv("LOG_DIR", "/tmp/x")
    get_settings.cache_clear()
    assert log_dir() == Path("/tmp/x")


async def test_records_from_inner_tasks_go_to_the_interview_file(tmp_path: Path) -> None:
    setup_logging("INFO")
    brain_log, other = get_logger("brain"), get_logger("lm")
    with interview_log("abc") as ilog:
        assert ilog is not None and current() is ilog and current_interview_id.get() == "abc"
        assert ilog.path.parent == log_dir() / "interviews" and ilog.path.name.endswith("_abc.log")
        brain_log.info("inside main task")
        brain_log.debug("debug inside")

        async def worker() -> None:
            other.info("inside a task created in the context")

        await asyncio.create_task(worker())
        logging.getLogger("websockets.client").debug("Authorization: Bearer secret")
        logging.getLogger("httpx").info("third-party INFO is kept")
    brain_log.info("outside, after close")
    text = ilog.path.read_text()
    assert "[brain] inside main task" in text
    assert "DEBUG [brain] debug inside" in text  # file is always DEBUG for app.* loggers
    assert "[lm   ] inside a task created in the context" in text
    assert "Bearer secret" not in text  # third-party DEBUG never reaches the file
    assert "third-party INFO is kept" in text
    assert "outside, after close" not in text
    assert "log file" in text.splitlines()[0] and "log closed" in text.splitlines()[-1]
    assert current() is None and current_interview_id.get() is None
    assert not any(h is ilog.handler for h in logging.getLogger().handlers)


async def test_two_interviews_do_not_mix(tmp_path: Path) -> None:
    lg = get_logger("ws")

    async def run(iid: str) -> Path:
        with interview_log(iid) as ilog:
            assert ilog is not None
            for _ in range(3):
                lg.info("line for %s", iid)
                await asyncio.sleep(0)
            return ilog.path

    a, b = await asyncio.gather(run("one"), run("two"))
    assert "line for two" not in a.read_text() and "line for one" not in b.read_text()
    assert a.read_text().count("line for one") == 3


def test_summary_and_report_files(tmp_path: Path) -> None:
    with interview_log("files") as ilog:
        assert ilog is not None
        ilog.write_summary({"decisions": 2})
        ilog.write_report({"overall_score": 1.5})
    assert json.loads(ilog.summary_path.read_text()) == {"decisions": 2}
    assert ilog.summary_path.name.endswith("_files.summary.json")
    assert json.loads(ilog.report_path.read_text()) == {"overall_score": 1.5}


def test_disabled_by_setting(monkeypatch: Any) -> None:
    monkeypatch.setenv("INTERVIEW_LOGS", "0")
    get_settings.cache_clear()
    with interview_log("off") as ilog:
        assert ilog is None and current_interview_id.get() == "off"
    assert not (log_dir() / "interviews").exists()
