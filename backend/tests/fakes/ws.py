"""FakeBridge: stands in for LiveBridge in loop/route tests. Shared by AMI-14, AMI-22, AMI-11."""

from __future__ import annotations

import asyncio

from app.call import Call


class FakeBridge:
    def __init__(self, call: Call) -> None:
        self.call = call
        self.connected = asyncio.Event()
        self.closed = False
        self.sent_text: list[str] = []
        self.tool_responses: list[tuple[str, str, bool]] = []
        self._stop = asyncio.Event()

    async def run(self) -> None:
        """Pretend to connect at once, then idle until close()."""
        self.connected.set()
        await self._stop.wait()

    async def send_text(self, text: str) -> None:
        self.sent_text.append(text)

    async def send_tool_response(self, call_id: str, say: str, end: bool) -> None:
        self.tool_responses.append((call_id, say, end))

    async def close(self) -> None:
        self.closed = True
        self._stop.set()
