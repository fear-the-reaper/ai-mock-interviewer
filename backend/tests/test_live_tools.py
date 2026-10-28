from types import SimpleNamespace

from google.genai import types

from app.live.prompt import INTERVIEWER_VOICE_PROMPT, PROMPT_VERSION
from app.live.tools import NEXT_LINE_DECLARATION, TOOLS_CONFIG, is_next_line, next_line_response


def test_declaration_matches_document() -> None:
    assert NEXT_LINE_DECLARATION == {
        "name": "next_line",
        "description": "Get the exact line to say next. Call before every reply.",
        "behavior": "NON_BLOCKING",
    }
    assert TOOLS_CONFIG == [{"function_declarations": [NEXT_LINE_DECLARATION]}]


def test_response_is_when_idle_with_say_and_end() -> None:
    r = next_line_response("call-1", "Tell me about yourself.", False)
    assert r.id == "call-1"
    assert r.name == "next_line"
    assert r.response == {"say": "Tell me about yourself.", "end": False}
    assert r.scheduling == types.FunctionResponseScheduling.WHEN_IDLE


def test_response_end_true_only_for_closing() -> None:
    assert next_line_response("c", "That's all my questions.", True).response["end"] is True
    assert next_line_response("c", "", False).response == {"say": "", "end": False}


def test_is_next_line() -> None:
    assert is_next_line(SimpleNamespace(name="next_line"))
    assert not is_next_line(SimpleNamespace(name="other"))
    assert not is_next_line(None)


def test_prompt_contains_every_outline_rule() -> None:
    p = INTERVIEWER_VOICE_PROMPT
    assert PROMPT_VERSION.startswith("voice-v")
    for needle in (
        "Begin.",
        "[silent 60s]",
        "next_line",
        "Okay.",
        "Thanks.",
        "exactly as written",
        'If "say" is empty, say nothing',
        "never give hints",
    ):
        assert needle in p, needle


def test_blocking_mode_declaration_and_response() -> None:
    from app.live.tools import next_line_declaration, tools_config

    assert "behavior" not in next_line_declaration(blocking=True)
    decl = next_line_declaration(blocking=True)
    assert tools_config(blocking=True) == [{"function_declarations": [decl]}]
    r = next_line_response("c", "Hi.", False, blocking=True)
    assert r.response == {"say": "Hi.", "end": False} and r.scheduling is None
    non_blocking = next_line_response("c", "Hi.", False)
    assert non_blocking.scheduling == types.FunctionResponseScheduling.WHEN_IDLE
