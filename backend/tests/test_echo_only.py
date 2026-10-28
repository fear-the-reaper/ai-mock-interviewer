"""tests/e2e/BUGS.md #14: an echo of the interviewer's line was judged as the answer.

Session 3d1ffa84 (26 Oct, speakers and no headphones): Maya's opening came back through the
mic, Live ended the opening as `interrupted` near its end, and the next turn's whole transcript
was a piece of the opening. Check judged the audio as an off-topic answer and moved on, which in
a one-question interview was the closing. Now an echo-only turn is not an answer: nothing is
judged or moves on, and a line it cut off is delivered again (at most MAX_LINE_REPROMPTS times).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.brain import MAX_LINE_REPROMPTS, Brain, State, detect_echo
from app.call import ClientEnd, InputTranscript, SpeechStarted, ToolCall
from app.models import CheckOutput, load_bank, load_rubric
from tests.fakes import lm as fake
from tests.test_feedback_stage import Run, _reset  # noqa: F401  (fixture)
from tests.test_stages import PCM

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
ECHO = "a 25-minute mock interview for a mid-level backend"  # a piece of the opening


def one_question_brain() -> Brain:
    """A session built from an interview (no intro, spoken feedback), one question, like
    3d1ffa84: the opening ends with question 1."""
    bank = load_bank(SAMPLES / "bank.json")
    bank = bank.model_copy(update={"questions": bank.questions[:1]})
    return Brain(
        bank, load_rubric(SAMPLES / "rubric.json"), candidate_name="Hussain", feedback_stage=True
    )


async def opening(r: Run) -> str:
    await r.push(ToolCall("c1"))
    line = r.bridge.tool_responses[-1][1]
    assert detect_echo(ECHO, line) == (None, "full")
    return line


async def echo_turn(r: Run, call_id: str, state: str = "listening") -> None:
    r.call.answer_buffer.extend(PCM)  # the echo's audio
    await r.push(InputTranscript(ECHO, at=1.0), ToolCall(call_id, state=state))  # type: ignore[arg-type]


def judged() -> list[str]:
    return [c["schema"] for c in fake.calls if c["schema"] in ("CheckOutput", "FlowOutput")]


def says(r: Run) -> list[dict[str, Any]]:
    return [e for e in r.drain() if isinstance(e, dict) and e.get("event") == "say"]


async def test_echo_after_a_cut_off_opening_redelivers_it_and_nothing_moves_on() -> None:
    """The replay: interrupted opening, echo-only transcript, the opening again, then the
    candidate's real answer is judged."""
    r = await Run(one_question_brain()).start()
    line = await opening(r)
    await r.spoken(interrupted=True)  # the echo cut the opening off near its end
    await echo_turn(r, "c2")
    assert r.bridge.tool_responses[-1] == ("c2", line, False)  # the same line, delivered again
    assert says(r)[-1] == {"event": "say", "text": line, "kind": "opening", "redelivered": True}
    assert judged() == []  # no Check, no Flow
    b = r.brain
    assert b.state == State.SESSION and b.progress == (1, 1) and b.questions[0].result is None
    assert not b.has_pending_decision and len(r.call.answer_buffer) == 0  # the echo is dropped
    s = b.timings.summary()
    assert s["echo_only_turns"] == 1 and s["echo_redeliveries"] == 1
    await r.spoken()  # heard in full this time
    fake.push(CheckOutput(reason="r", relevant=True, action="move_on", say="", note="n"))
    await r.answer("A token bucket per key in Redis.", "c3")
    assert judged() == ["CheckOutput"]
    assert "A token bucket per key in Redis." in fake.calls[-1]["parts"][0]
    assert r.bridge.tool_responses[-1][0] == "c3" and says(r)[-1]["kind"] == "closing"
    await r.push(ClientEnd())
    await r.result()


async def test_echo_after_a_line_heard_in_full_keeps_listening() -> None:
    r = await Run(one_question_brain()).start()
    await opening(r)
    await r.spoken()  # played in full; the echo comes after it
    await echo_turn(r, "c2")
    assert r.bridge.tool_responses[-1] == ("c2", "", False)
    assert says(r)[-1]["kind"] == "empty"
    assert r.states()[-1] == "listening"
    assert judged() == [] and r.brain.progress == (1, 1) and r.brain.questions[0].result is None
    s = r.brain.timings.summary()
    assert s["echo_only_turns"] == 1 and s["echo_redeliveries"] == 0
    await r.push(ClientEnd())
    await r.result()


async def test_a_line_cut_off_by_echo_again_and_again_is_delivered_again_at_most_twice() -> None:
    r = await Run(one_question_brain()).start()
    line = await opening(r)
    for n in range(MAX_LINE_REPROMPTS):
        await r.spoken(interrupted=True)
        await echo_turn(r, f"e{n}")
        assert r.bridge.tool_responses[-1] == (f"e{n}", line, False)
    await r.spoken(interrupted=True)
    await echo_turn(r, "last")
    assert r.bridge.tool_responses[-1] == ("last", "", False)  # then the room keeps listening
    assert judged() == []
    s = r.brain.timings.summary()
    assert s["echo_only_turns"] == MAX_LINE_REPROMPTS + 1
    assert s["echo_redeliveries"] == MAX_LINE_REPROMPTS
    await r.push(ClientEnd())
    await r.result()


async def test_echo_while_the_line_is_being_spoken_gets_an_empty_say() -> None:
    r = await Run(one_question_brain()).start()
    line = await opening(r)
    r.turn += 1
    await r.push(SpeechStarted(turn=r.turn))  # Maya is speaking; her voice comes back
    await echo_turn(r, "c2", state="saying")
    assert r.bridge.tool_responses[-1] == ("c2", "", False)
    assert r.states()[-1] == "saying" and r.loop._pending is not None
    assert r.loop._pending.say == line and judged() == []
    await r.push(ClientEnd())
    await r.result()
