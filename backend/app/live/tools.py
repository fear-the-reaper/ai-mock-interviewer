"""The `next_line` tool: its declaration (overview, Live "Setup") and the response Live receives."""

from __future__ import annotations

from typing import Any

from google.genai import types

TOOL_NAME = "next_line"

# Exactly the declaration from the overview's Live "Setup" block.
NEXT_LINE_DECLARATION: dict[str, Any] = {
    "name": TOOL_NAME,
    "description": "Get the exact line to say next. Call before every reply.",
    "behavior": "NON_BLOCKING",
}

TOOLS_CONFIG: list[dict[str, Any]] = [{"function_declarations": [NEXT_LINE_DECLARATION]}]


def next_line_declaration(*, blocking: bool = False) -> dict[str, Any]:
    """The document's declaration, or its named fallback: blocking (no `behavior`)."""
    decl = dict(NEXT_LINE_DECLARATION)
    if blocking:
        decl.pop("behavior")
    return decl


def tools_config(*, blocking: bool = False) -> list[dict[str, Any]]:
    return [{"function_declarations": [next_line_declaration(blocking=blocking)]}]


def next_line_response(
    call_id: str, say: str, end: bool, *, blocking: bool = False
) -> types.FunctionResponse:
    """The result Live receives. WHEN_IDLE lets Live finish its 'Okay.' before speaking `say`.
    In blocking mode (fallback) no scheduling is sent; Live speaks the line at once."""
    if blocking:
        return types.FunctionResponse(
            id=call_id, name=TOOL_NAME, response={"say": say, "end": bool(end)}
        )
    return types.FunctionResponse(
        id=call_id,
        name=TOOL_NAME,
        response={"say": say, "end": bool(end)},
        scheduling=types.FunctionResponseScheduling.WHEN_IDLE,
    )


def is_next_line(function_call: Any) -> bool:
    return getattr(function_call, "name", None) == TOOL_NAME
