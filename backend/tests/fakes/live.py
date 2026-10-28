from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any

OUT_BPS = 48_000


def sc(**kw: Any) -> SimpleNamespace:
    base = dict(
        model_turn=None,
        interrupted=False,
        turn_complete=False,
        input_transcription=None,
        output_transcription=None,
    )
    base.update(kw)
    return SimpleNamespace(
        server_content=SimpleNamespace(**base),
        tool_call=None,
        session_resumption_update=None,
        go_away=None,
    )


def audio_msg(seconds: float, byte: bytes = b"\x01") -> SimpleNamespace:
    data = byte * int(seconds * OUT_BPS)
    return sc(
        model_turn=SimpleNamespace(parts=[SimpleNamespace(inline_data=SimpleNamespace(data=data))])
    )


def tool_call_msg(call_id: str = "c1", name: str = "next_line") -> SimpleNamespace:
    return SimpleNamespace(
        server_content=None,
        session_resumption_update=None,
        go_away=None,
        tool_call=SimpleNamespace(function_calls=[SimpleNamespace(id=call_id, name=name)]),
    )


def in_tx(text: str) -> SimpleNamespace:
    return sc(input_transcription=SimpleNamespace(text=text))


def out_tx(text: str) -> SimpleNamespace:
    return sc(output_transcription=SimpleNamespace(text=text))


def turn_complete() -> SimpleNamespace:
    return sc(turn_complete=True)


def interrupted() -> SimpleNamespace:
    return sc(interrupted=True)


def resumption(handle: str) -> SimpleNamespace:
    return SimpleNamespace(
        server_content=None,
        tool_call=None,
        go_away=None,
        session_resumption_update=SimpleNamespace(resumable=True, new_handle=handle),
    )


class FakeLiveSession:
    """In-memory stand-in for the google-genai live session."""

    def __init__(self) -> None:
        self.incoming: asyncio.Queue[Any] = asyncio.Queue()
        self.sent_audio: list[bytes] = []
        self.stream_ends = 0  # AMI-40: audio_stream_end=True received
        self.sent_text: list[str] = []
        self.sent_tool_responses: list[Any] = []
        self.configs: list[dict[str, Any]] = []

    async def send_realtime_input(self, *, audio: Any = None, audio_stream_end: Any = None) -> None:
        if audio_stream_end:
            self.stream_ends += 1
        if audio is not None:
            self.sent_audio.append(audio.data)

    async def send_client_content(self, *, turns: Any, turn_complete: bool = True) -> None:
        self.sent_text.append(turns[0].parts[0].text)

    async def send_tool_response(self, *, function_responses: list[Any]) -> None:
        self.sent_tool_responses.extend(function_responses)

    async def receive(self) -> AsyncIterator[Any]:
        """Mimics google-genai: the generator ends after a turn_complete (or interrupted) message,
        and ends without yielding when the connection is closed (None sentinel)."""
        while True:
            msg = await self.incoming.get()
            if msg is None:
                return
            if isinstance(msg, Exception):
                raise msg
            yield msg
            sc = getattr(msg, "server_content", None)
            if sc is not None and (
                getattr(sc, "turn_complete", False) or getattr(sc, "interrupted", False)
            ):
                return

    async def push(self, *msgs: Any) -> None:
        for m in msgs:
            await self.incoming.put(m)
        await settle()

    async def end(self) -> None:
        await self.incoming.put(None)


def fake_connect(session: FakeLiveSession):
    @asynccontextmanager
    async def connect(config: dict[str, Any]) -> AsyncIterator[FakeLiveSession]:
        session.configs.append(config)
        yield session

    return connect


async def settle(n: int = 25) -> None:
    for _ in range(n):
        await asyncio.sleep(0)
