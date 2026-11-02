"""AMI-58: a process-wide cap on simultaneous interviews (`MAX_CONCURRENT_INTERVIEWS`, 0 = off).

AMI-57 measured the e2-micro: one interview passes, two degrade both once the CPU burst runs
out. A candidate who arrives at the cap is refused (close 4429 "interviewer busy") before
anything starts, so the interviews already running keep their audio.

`/ws/call` and the dev room share one count. `acquire` checks and counts with no `await` in
between, so under asyncio two sockets arriving together can't both take the last slot. Callers
release in a `finally`, whatever ends the session.
"""

from __future__ import annotations

from app.config import get_settings
from app.log import get_logger

log = get_logger("ws")

CLOSE_BUSY = 4429
BUSY_REASON = "interviewer busy"


class InterviewSlots:
    def __init__(self) -> None:
        self.in_use = 0

    @staticmethod
    def cap() -> int:
        return max(0, get_settings().MAX_CONCURRENT_INTERVIEWS)

    def _usage(self) -> str:
        cap = self.cap()
        return f"{self.in_use}/{cap if cap else 'unlimited'}"

    def acquire(self, session_id: str) -> bool:
        """Take a slot for this session; False (nothing taken) when the cap is reached."""
        cap = self.cap()
        if cap and self.in_use >= cap:
            log.warning(
                "interview=%s refused: interviewer busy (%s in use)", session_id, self._usage()
            )
            return False
        self.in_use += 1
        log.info("interview=%s slot taken (%s in use)", session_id, self._usage())
        return True

    def release(self, session_id: str) -> None:
        self.in_use = max(0, self.in_use - 1)
        log.info("interview=%s slot released (%s in use)", session_id, self._usage())


slots = InterviewSlots()
