"""AMI-31 / tests/e2e/BUGS.md #12: the output gate checks what Live is saying.

The first audio of the Brain's line is held until Live's output transcript (which arrives with
the first audio in every recorded turn) shows it is that line. Placeholders (`<no speech
detected>`) and other speech are dropped and the turn counts as not delivered, so the #8
re-prompt runs. Also: eos→tool_call counts once per candidate utterance.
"""

from __future__ import annotations

import logging
from typing import Any

import pytest

from app.call import SpeechStarted, TurnComplete
from app.live.session import REPROMPT_TEXT, line_verdict
from app.timings import Timings
from tests.fakes.live import (
    audio_msg,
    in_tx,
    interrupted,
    out_tx,
    tool_call_msg,
    turn_complete,
)
from tests.test_live_session import Harness, settings  # noqa: F401  (fixture)

LINE = (
    "Got it. Thinking about your work building this interview preparation product, tell me "
    "about a challenge you faced recently."
)
QLINE = "Walk me through how you would design a rate limiter for a public API, step by step."


@pytest.fixture
async def h(settings: Any) -> Any:  # noqa: F811
    harness = await Harness(settings).start()
    yield harness
    if harness.task and not harness.task.done():
        await harness.stop()


def audio_out(h: Harness) -> int:
    """Bytes forwarded to the browser since the last call."""
    return sum(len(i) for i in h.client_items() if isinstance(i, bytes))


def completes(items: list[Any]) -> list[TurnComplete]:
    return [i for i in items if isinstance(i, TurnComplete)]


async def line_sent(h: Harness, say: str = LINE, call_id: str = "c1") -> None:
    await h.session.push(tool_call_msg(call_id), turn_complete())
    await h.bridge.send_tool_response(call_id, say, False)


# ---- the verdict -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("heard", "verdict"),
    [
        ("", None),
        ("<no speech ", "drop"),
        ("<no speech>{pause}", "drop"),
        ("{pause}", "drop"),
        ("Got it. Thinking ", "line"),
        ("Got", "line"),
        ("Thank you. ", "ack"),
        ("Thank", "ack"),
        ("Thank you. Got it. Thinking", "line"),
        ("Okay. Let me tell you about my weekend.", "drop"),
        ("Sure, let me", "drop"),
        ("Here is something else entirely", "drop"),
    ],
)
def test_line_verdict(heard: str, verdict: str | None) -> None:
    assert line_verdict(LINE, heard) == verdict


# ---- BUGS.md #12 -------------------------------------------------------------------------------


@pytest.mark.parametrize("duplicate_say", ["", LINE])
async def test_placeholder_in_a_carried_turn_is_never_forwarded(
    h: Harness,
    duplicate_say: str,
    caplog: Any,
) -> None:
    """dev-a73adbe7 02:20:00.9–02:20:06: the line is sent, a duplicate call is answered, and
    Live voices 1.4 s of `<no speech detected>` in the next (carried) turn."""
    await line_sent(h)
    await h.session.push(tool_call_msg("c2"))  # the duplicate, 0.5 s later
    await h.bridge.send_tool_response("c2", duplicate_say, False)
    await h.session.push(turn_complete())
    h.inbox_items(), h.client_items()
    with caplog.at_level(logging.WARNING, logger="app.live"):
        await h.session.push(
            out_tx("<no speech "),  # comes with the first audio, as in the log
            audio_msg(1.4),
            out_tx("detected>"),
            turn_complete(),
        )
    assert audio_out(h) == 0  # the candidate hears nothing
    items = h.inbox_items()
    assert not [i for i in items if isinstance(i, SpeechStarted)]
    done = completes(items)[-1]
    assert done.delivered is False and done.missed_line is True  # → the #8 re-prompt runs
    assert h.call.state == "thinking"
    entry = h.bridge.turn_log[-1]
    assert entry["gate"] == "drop" and entry["hold_ms"] == 0 and h.bridge.gated_drops == 1
    assert any("dropped after 0ms hold" in r.message for r in caplog.records)
    # the real line follows (after the re-prompt) and plays
    await h.session.push(out_tx("Got it. Thinking "), audio_msg(1.0), turn_complete())
    assert audio_out(h) == 48_000
    assert completes(h.inbox_items())[-1].delivered is True


async def test_line_held_until_its_transcript_arrives(h: Harness) -> None:
    await line_sent(h)
    await h.session.push(audio_msg(0.3))  # audio first, no transcript yet
    assert audio_out(h) == 0 and h.call.state == "thinking"
    h.t += 0.2
    await h.session.push(out_tx("Got it. "))
    assert audio_out(h) == 14_400 and h.call.state == "saying"  # released, then the rest
    await h.session.push(audio_msg(0.5), turn_complete())
    assert audio_out(h) == 24_000
    assert h.bridge.turn_log[-1]["hold_ms"] == 200 and h.bridge.turn_log[-1]["gate"] == "line"


async def test_hold_cap_forwards_unchecked_and_a_late_transcript_confirms(
    h: Harness, caplog: Any
) -> None:
    await line_sent(h)
    await h.session.push(audio_msg(0.2))
    h.t += 0.35  # past LIVE_GATE_HOLD_MS (300)
    with caplog.at_level(logging.WARNING, logger="app.live"):
        await h.session.push(audio_msg(0.2))
    assert any("forwarded unchecked" in r.message for r in caplog.records)
    assert audio_out(h) == 19_200 and h.call.state == "saying"
    await h.session.push(out_tx("Got it. Thinking "), audio_msg(0.5), turn_complete())
    assert audio_out(h) == 24_000
    assert completes(h.inbox_items())[-1].delivered is True
    assert h.bridge.turn_log[-1]["gate"] == "line"


async def test_late_placeholder_after_the_cap_cuts_the_rest(h: Harness) -> None:
    await line_sent(h)
    await h.session.push(audio_msg(0.2))
    h.t += 0.35
    await h.session.push(audio_msg(0.2))  # forwarded unchecked
    assert audio_out(h) == 19_200
    await h.session.push(out_tx("<no speech "), audio_msg(1.0), turn_complete())
    assert audio_out(h) == 0  # the rest is dropped
    done = completes(h.inbox_items())[-1]
    assert done.delivered is False and done.missed_line is True
    assert h.call.state == "thinking" and h.bridge.gated_drops == 1


async def test_leading_acknowledgement_then_the_line(h: Harness) -> None:
    await line_sent(h, QLINE)
    await h.session.push(out_tx("Thank you. "), audio_msg(0.5))
    assert audio_out(h) == 24_000  # the acknowledgement plays
    assert not [i for i in h.inbox_items() if isinstance(i, SpeechStarted)]
    assert h.call.state == "thinking"  # not the line yet
    await h.session.push(out_tx("Walk me through "), audio_msg(1.0), turn_complete())
    items = h.inbox_items()
    assert len([i for i in items if isinstance(i, SpeechStarted)]) == 1
    assert completes(items)[-1].delivered is True and audio_out(h) == 48_000


async def test_leading_acknowledgement_then_something_else_is_cut(h: Harness) -> None:
    await line_sent(h, QLINE)
    await h.session.push(out_tx("Okay. "), audio_msg(0.4))
    await h.session.push(out_tx("Let me tell you about my weekend."), audio_msg(1.5))
    await h.session.push(turn_complete())
    assert audio_out(h) == 19_200  # only "Okay."
    done = completes(h.inbox_items())[-1]
    assert done.delivered is False and done.missed_line is True and h.bridge.gated_drops == 1


async def test_mismatch_from_the_first_chunk_is_dropped(h: Harness) -> None:
    await line_sent(h, QLINE)
    await h.session.push(out_tx("Here is something else entirely"), audio_msg(1.0), turn_complete())
    assert audio_out(h) == 0
    assert completes(h.inbox_items())[-1].missed_line is True


async def test_placeholder_with_no_line_pending_is_dropped(h: Harness) -> None:
    await line_sent(h, QLINE)
    await h.session.push(out_tx(QLINE), audio_msg(1.0), turn_complete())  # the line, spoken
    audio_out(h)
    await h.session.push(tool_call_msg("c2"))
    await h.bridge.send_tool_response("c2", "", False)  # nothing more to say
    await h.session.push(turn_complete())
    await h.session.push(out_tx("<no speech detected>"), audio_msg(1.0), turn_complete())
    assert audio_out(h) == 0 and h.bridge.gated_drops == 1


async def test_a_second_rendering_in_the_same_turn_is_dropped(h: Harness) -> None:
    await line_sent(h, QLINE)
    await h.session.push(out_tx(QLINE), audio_msg(2.0))
    await h.session.push(out_tx(" Walk me through how you"), audio_msg(1.0), turn_complete())
    assert audio_out(h) == 96_000  # the first rendering only
    assert h.bridge.turn_log[-1]["gate"] == "drop"


async def test_interruption_during_the_hold_plays_nothing(h: Harness) -> None:
    await line_sent(h)
    await h.session.push(audio_msg(0.3), interrupted())
    assert audio_out(h) == 0
    done = completes(h.inbox_items())[-1]
    assert done.delivered is False and done.interrupted and not done.missed_line


# ---- the eos→tool_call metric -----------------------------------------------------------------


async def test_eos_counts_once_per_utterance_and_skips_system_triggered_calls(
    h: Harness, caplog: Any
) -> None:
    await h.session.push(in_tx("my answer"))
    h.t += 0.3
    with caplog.at_level(logging.INFO, logger="app.live"):
        await h.session.push(tool_call_msg("c1"))  # measured: 300 ms
        await h.bridge.send_tool_response("c1", QLINE, False)
        h.t += 0.5
        await h.session.push(tool_call_msg("c2"), turn_complete())  # duplicate
        await h.bridge.send_tool_response("c2", QLINE, False)
        await h.bridge.send_text(REPROMPT_TEXT)
        await h.session.push(tool_call_msg("c3"), turn_complete())  # re-prompt-triggered
        await h.bridge.send_tool_response("c3", QLINE, False)
        await h.bridge.send_text("[feedback ready]")
        await h.session.push(tool_call_msg("c4"), turn_complete())  # system-triggered
    measured = [r.message for r in caplog.records if "next_line called" in r.message]
    assert "eos→tool_call=300ms" in measured[0]
    assert all("not measured" in m for m in measured[1:])
    await h.session.push(out_tx("Walk me "), audio_msg(1.0), turn_complete())  # carried turn
    eos = Timings(turns=h.bridge.turn_log).summary()["eos_to_tool_ms"]
    assert eos["n"] == 1 and eos["median"] == 300  # not the duplicate, not the carried copy


def test_summary_has_gate_hold_and_drops() -> None:
    tm = Timings(
        turns=[
            {"hold_ms": 0, "gate": "line"},
            {"hold_ms": 200, "gate": "line"},
            {"hold_ms": 0, "gate": "drop"},
            {"hold_ms": None, "gate": None},
        ]
    )
    s = tm.summary()
    assert s["gate_hold_ms"]["n"] == 3 and s["gate_hold_ms"]["max"] == 200
    assert s["gated_drops"] == 1
    assert "gated_drops=1" in tm.format_block()
