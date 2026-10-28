"""tests/e2e/BUGS.md #7-#11 (feedback stage and unspoken lines), with LM_FAKE and fake bridges.

#7  the candidate talking over the spoken feedback, or the session ending in the feedback stage,
    still ends COMPLETE with the report saved;
#8  a Live turn that ends without the pending line is re-prompted ("Call next_line now.") at
    most twice, then the loop continues as if it was heard;
#9  the analysis is told when a no_answer question was answered off the point, not silent;
#10 the interviewer stays "thinking" from the closing line until the feedback is spoken;
#11 a line interrupted in its first words was said: not an acknowledgement, not repeated.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from app import brain as brain_mod
from app.call import (
    Call,
    ClientEnd,
    InactivityClock,
    InputTranscript,
    PlaybackDone,
    SocketClosed,
    SpeechStarted,
    ToolCall,
    TurnComplete,
)
from app.config import get_settings
from app.lm.grade import AnswerTiming
from app.lm.prompts import analyze as p_analyze
from app.models import AnalysisOutput, CheckOutput
from tests.fakes import lm as fake
from tests.fakes.live import (
    audio_msg,
    in_tx,
    interrupted,
    out_tx,
    tool_call_msg,
    turn_complete,
)
from tests.test_ack_turns import h  # noqa: F401  (bridge harness fixture)
from tests.test_interview_loop import FakeBrain, RecordingHooks, settle
from tests.test_live_session import Harness, settings  # noqa: F401  (fixture)
from tests.test_stages import PCM, DeliveryBridge, new_brain, timing

REPROMPT = "Call next_line now."
SPOKEN = "Hussain, good work. Your full report is on screen now."


@pytest.fixture(autouse=True)
def _reset(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("FLOW_PROMPT", "v4")
    monkeypatch.setenv("CHECK_PROMPT", "v3")
    monkeypatch.setattr(brain_mod, "MISSED_LINE_GRACE_S", 0.05)
    monkeypatch.setattr(brain_mod, "REPROMPT_WAIT_S", 0.1)
    get_settings.cache_clear()
    fake.reset()
    yield
    fake.reset()
    get_settings.cache_clear()


class Run:
    """An InterviewLoop on a delivery-reporting fake bridge; Live's side is pushed by hand."""

    def __init__(self, brain: Any = None, *, n: int = 1) -> None:
        self.call = Call("i1", "u1", InactivityClock(30, 60))
        self.bridge = DeliveryBridge(self.call)
        self.brain = brain if brain is not None else new_brain(n=n)
        self.hooks = RecordingHooks()
        self.loop = brain_mod.InterviewLoop(self.call, self.bridge, self.brain, hooks=self.hooks)
        self.turn = 0
        self.events: list[Any] = []
        self.task: asyncio.Task[str] | None = None

    async def start(self) -> Run:
        self.task = asyncio.create_task(self.loop.run())
        self.bridge.connected.set()
        await settle()
        return self

    async def push(self, *evs: Any) -> None:
        for e in evs:
            await self.call.inbox.put(e)
        await settle(60)

    async def spoken(self, *, playback: bool = True, interrupted: bool = False) -> None:
        """Live speaks the pending line in a new turn (optionally cut short by the candidate)."""
        self.turn += 1
        t = self.turn
        evs: list[Any] = [
            SpeechStarted(turn=t),
            TurnComplete("x", spoke=True, turn=t, delivered=True, interrupted=interrupted),
        ]
        if playback and not interrupted:
            evs.append(PlaybackDone(turn=t))
        await self.push(*evs)

    async def missed(self, *, started: bool = False) -> None:
        """Live's turn ends without the line (e.g. `<no speech>{pause}`)."""
        self.turn += 1
        evs: list[Any] = [SpeechStarted(turn=self.turn)] if started else []
        evs.append(
            TurnComplete(
                "<no speech>{pause}", spoke=True, turn=self.turn, delivered=False, missed_line=True
            )
        )
        await self.push(*evs)

    async def answer(self, text: str, call_id: str) -> None:
        self.call.answer_buffer.extend(PCM)
        await self.push(InputTranscript(text, at=1.0), ToolCall(call_id))

    async def to_closing(self) -> str:
        """Opening, intro, one answer: returns the closing line (sent, not yet spoken)."""
        await self.push(ToolCall("c1"))
        await self.spoken()
        await self.answer("I'm a software engineer.", "c2")
        await self.spoken()
        await self.answer("A token bucket.", "c3")
        return self.bridge.tool_responses[-1][1]

    async def wait_text(self, text: str, n: int = 1) -> None:
        for _ in range(200):
            if self.bridge.sent_text.count(text) >= n:
                return
            await asyncio.sleep(0.01)
        raise AssertionError(f"{text!r} x{n} never sent: {self.bridge.sent_text}")

    def drain(self) -> list[Any]:
        while not self.call.to_client.empty():
            self.events.append(self.call.to_client.get_nowait())
        return self.events

    def states(self, since: int = 0) -> list[str]:
        return [
            e["state"]
            for e in self.drain()[since:]
            if isinstance(e, dict) and e.get("event") == "state"
        ]

    async def result(self) -> str:
        assert self.task is not None
        return await asyncio.wait_for(self.task, 3)


def staged(analysis: AnalysisOutput | None = None) -> Run:
    fake.push(analysis or AnalysisOutput(summary="s", spoken_feedback=SPOKEN))
    return Run(n=1)


async def _feedback_sent(r: Run) -> None:
    """Closing spoken and heard, feedback ready, Live asks for it: the feedback line goes out."""
    await r.spoken()
    await r.wait_text("[feedback ready]")
    await r.push(ToolCall(f"fb{r.turn}"))
    say = r.bridge.tool_responses[-1]
    assert say[1].startswith("Your overall score is") and say[2] is True


# ---- #7: the feedback stage cannot hang, and the report is kept ---------------------------------


async def test_report_saved_as_soon_as_the_analysis_is_done() -> None:
    r = await staged().start()
    await r.to_closing()
    await r.spoken()
    await r.wait_text("[feedback ready]")
    assert len(r.hooks.reports) == 1 and not r.task.done()  # saved before it is spoken
    await r.push(ToolCall("c4"))
    await r.spoken()
    assert await r.result() == "COMPLETE"
    assert len(r.hooks.reports) == 1  # not saved a second time
    assert r.hooks.statuses[-1] == ("COMPLETE", True)


async def test_candidate_talking_over_the_feedback_completes_the_interview() -> None:
    """BUGS.md #7: the feedback turn is interrupted; no playback_done follows."""
    r = await staged().start()
    await r.to_closing()
    await _feedback_sent(r)
    await r.spoken(interrupted=True)
    assert await r.result() == "COMPLETE"
    assert len(r.hooks.reports) == 1 and r.hooks.statuses[-1] == ("COMPLETE", True)
    assert {"event": "ended", "status": "COMPLETE"} in r.drain()


async def test_speech_during_the_feedback_gets_an_empty_line() -> None:
    r = await staged().start()
    await r.to_closing()
    await _feedback_sent(r)
    r.turn += 1
    await r.push(SpeechStarted(turn=r.turn))
    r.call.answer_buffer.extend(PCM)
    await r.push(InputTranscript("Thank you so much.", at=9.0), ToolCall("c9", state="saying"))
    assert r.bridge.tool_responses[-1] == ("c9", "", False)  # nothing more to say
    await r.push(
        TurnComplete("x", spoke=True, turn=r.turn, delivered=True), PlaybackDone(turn=r.turn)
    )
    assert await r.result() == "COMPLETE"


async def test_feedback_completes_without_its_playback_done(monkeypatch: Any) -> None:
    monkeypatch.setattr(brain_mod, "FEEDBACK_COMPLETE_SLACK_S", 0.05)
    r = await staged().start()
    await r.to_closing()
    await _feedback_sent(r)
    await r.spoken(playback=False)  # the client never reports the end of playback
    assert await r.result() == "COMPLETE"
    assert len(r.hooks.reports) == 1


@pytest.mark.parametrize("end", [SocketClosed, ClientEnd])
async def test_session_ending_after_the_analysis_keeps_the_report(end: type) -> None:
    r = await staged().start()
    await r.to_closing()
    await r.spoken()
    await r.wait_text("[feedback ready]")
    await r.push(end())
    assert await r.result() == "COMPLETE"
    assert len(r.hooks.reports) == 1 and r.hooks.statuses[-1] == ("COMPLETE", True)
    assert r.drain().count({"event": "ended", "status": "COMPLETE"}) == 1


async def test_socket_closing_during_the_analysis_finishes_it_and_saves_the_report() -> None:
    r = staged()
    gate = asyncio.Event()
    orig = r.brain.prepare_feedback

    async def slow(iid: str) -> str:
        await gate.wait()
        return await orig(iid)

    r.brain.prepare_feedback = slow
    await r.start()
    await r.to_closing()
    await r.spoken()  # closing heard; the analysis is still running
    await r.push(SocketClosed())
    assert {"event": "ended", "status": "COMPLETE"} in r.drain()  # the page opens the report
    assert not r.task.done() and ("ANALYZING", False) in r.hooks.statuses
    gate.set()
    assert await r.result() == "COMPLETE"
    assert len(r.hooks.reports) == 1 and r.hooks.statuses[-1] == ("COMPLETE", True)
    assert r.drain().count({"event": "ended", "status": "COMPLETE"}) == 1


async def test_ending_before_the_closing_is_spoken_is_still_aborted() -> None:
    r = await staged().start()
    await r.to_closing()  # the closing line is sent but not started: the decision is pending
    await r.push(ClientEnd())
    assert await r.result() == "ABORTED"
    assert r.hooks.reports == []


# ---- #10: "thinking" while the feedback is prepared ---------------------------------------------


async def test_state_stays_thinking_from_the_closing_until_the_feedback() -> None:
    r = staged()
    gate = asyncio.Event()
    orig = r.brain.prepare_feedback

    async def slow(iid: str) -> str:
        await gate.wait()
        return await orig(iid)

    r.brain.prepare_feedback = slow
    await r.start()
    await r.to_closing()
    await r.push(SpeechStarted(turn=r.turn + 1))  # the closing line starts
    mark = len(r.drain())
    r.turn += 1
    await r.push(
        TurnComplete("x", spoke=True, turn=r.turn, delivered=True), PlaybackDone(turn=r.turn)
    )  # the closing has played
    assert r.call.state == "thinking"
    # The candidate says something; Live asks for a line; there is none yet.
    r.call.answer_buffer.extend(PCM)
    await r.push(InputTranscript("Okay, thanks.", at=5.0), ToolCall("c4"))
    assert r.bridge.tool_responses[-1][1] == ""
    assert r.call.state == "thinking"
    gate.set()
    await r.wait_text("[feedback ready]")
    await r.push(ToolCall("c5"))
    assert "listening" not in r.states(mark)  # never invited to talk in the feedback stage
    stage = [e for e in r.drain() if isinstance(e, dict) and e.get("event") == "stage"]
    assert stage[-1]["stage"] == "feedback"
    await r.spoken()
    assert await r.result() == "COMPLETE"


# ---- #8: a line Live did not speak --------------------------------------------------------------


def plain_run() -> Run:
    return Run(FakeBrain([brain_mod.NextLine("Hi. Q1?"), brain_mod.NextLine("Thanks. Q2?")]))


async def test_bridge_flags_a_no_speech_turn_as_a_missed_line(h: Harness) -> None:  # noqa: F811
    await h.session.push(tool_call_msg("c1"), turn_complete())
    await h.bridge.send_tool_response("c1", "Okay. Next question: how do you test it?", False)
    await h.session.push(audio_msg(0.8), out_tx("<no speech>{pause}"), turn_complete())
    done = [i for i in h.inbox_items() if isinstance(i, TurnComplete)]
    assert [t.missed_line for t in done] == [False, True]  # not the tool-call turn
    assert done[-1].delivered is False and h.call.state == "thinking"
    assert REPROMPT not in h.session.sent_text  # the loop decides when to re-prompt


async def test_bridge_ack_begun_before_the_line_is_not_a_missed_line(h: Harness) -> None:  # noqa: F811
    await h.session.push(tool_call_msg("c1"), audio_msg(0.4))
    await h.bridge.send_tool_response("c1", "What did you do next on launch day?", False)
    await h.session.push(audio_msg(0.4), out_tx("Thank you."), turn_complete())
    done = [i for i in h.inbox_items() if isinstance(i, TurnComplete)]
    assert [t.missed_line for t in done] == [False]


async def test_missed_line_is_re_prompted_after_a_grace_and_re_delivered() -> None:
    r = await plain_run().start()
    await r.push(ToolCall("c1"))
    await r.missed()
    assert REPROMPT not in r.bridge.sent_text  # Live may still speak it on its own
    await r.wait_text(REPROMPT)
    await r.push(ToolCall("c2", state="thinking"))
    assert r.bridge.tool_responses[-1] == ("c2", "Hi. Q1?", False)  # the same line again
    assert len(r.brain.calls) == 1  # the Brain did not advance
    await r.spoken()
    assert r.call.state == "listening" and r.call.clock.running
    assert r.loop.timings.line_reprompts == 1 and r.loop.timings.lines_given_up == 0
    await r.push(ClientEnd())
    await r.result()


async def test_line_spoken_in_the_next_turn_needs_no_re_prompt() -> None:
    r = await plain_run().start()
    await r.push(ToolCall("c1"))
    await r.missed()
    await r.spoken()
    await asyncio.sleep(0.15)
    assert REPROMPT not in r.bridge.sent_text
    await r.push(ClientEnd())
    await r.result()


async def test_re_prompt_racing_the_line_gets_an_empty_say() -> None:
    r = await plain_run().start()
    await r.push(ToolCall("c1"))
    await r.missed()
    await r.wait_text(REPROMPT)
    await r.spoken()  # Live spoke the line before it read the re-prompt
    await r.push(ToolCall("c2", state="listening"))
    assert r.bridge.tool_responses[-1] == ("c2", "", False)
    assert len(r.brain.calls) == 1  # no empty answer judged
    assert r.call.state == "listening"
    await r.push(ClientEnd())
    await r.result()


async def test_closing_line_given_up_after_two_re_prompts_still_reaches_the_feedback() -> None:
    """BUGS.md #8 (interview cce395f1): the closing starts, is `<no speech>`, nothing follows."""
    r = await staged().start()
    closing = await r.to_closing()
    await r.missed(started=True)  # speech started: the closing decision is committed
    assert r.call.state != "listening"
    await r.wait_text(REPROMPT)
    await r.push(ToolCall("c4", state="thinking"))
    assert r.bridge.tool_responses[-1][1] == closing  # re-delivered
    await r.missed()
    await r.wait_text(REPROMPT, 2)
    await r.wait_text("[feedback ready]")  # Live stays silent: given up, feedback goes ahead
    assert r.bridge.sent_text.count(REPROMPT) == 2
    assert r.loop.timings.line_reprompts == 2 and r.loop.timings.lines_given_up == 1
    assert r.call.state == "thinking" and not r.call.clock.running
    await r.push(ToolCall("c5"))
    assert r.bridge.tool_responses[-1][1].startswith("Your overall score is")
    await r.spoken()
    assert await r.result() == "COMPLETE"


async def test_given_up_question_line_starts_listening() -> None:
    r = await plain_run().start()
    await r.push(ToolCall("c1"))
    for n in (1, 2):
        await r.missed()
        await r.wait_text(REPROMPT, n)
    await r.missed()
    await asyncio.sleep(0.15)
    assert r.loop.timings.lines_given_up == 1
    assert r.call.state == "listening" and r.call.clock.running  # the inactivity clock guards it
    await r.push(ClientEnd())
    await r.result()


# ---- #9: off-topic answers are not silence -----------------------------------------------------


async def test_analysis_is_told_an_off_topic_answer_from_silence() -> None:
    b = new_brain(n=2)
    await b.next_line(b"")
    await b.next_line(PCM, transcript_words=5, timing=timing("about me"))
    fake.push(
        CheckOutput(
            reason="talks about hiking, not rate limiting", relevant=False, action="move_on", say=""
        )
    )
    await b.next_line(PCM, transcript_words=6, timing=timing("I enjoy hiking at weekends."))
    fake.push(CheckOutput(reason="no answer given", relevant=False, action="move_on", say=""))
    await b.next_line(
        PCM, transcript_words=None, timing=AnswerTiming(question_asked_at=0.0, chunks=[])
    )
    fake.push(AnalysisOutput(summary="s", spoken_feedback=SPOKEN))
    await b.prepare_feedback("i1")
    call = [
        c
        for c in fake.calls
        if c["schema"] in ("AnalysisOutput", "AnalysisV4Output", "AnalysisV5Output")
    ][-1]
    assert p_analyze.NO_ANSWER_CLAUSE in call["system"]
    payload = json.loads(call["parts"][0].split("\n", 1)[1])
    q1, q2 = payload["questions"]
    assert q1["status"] == "no_answer" and q1["answer_status"] == "not_addressed"
    assert q1["candidate_said"] == "I enjoy hiking at weekends."
    assert q1["decision_reason"] == "talks about hiking, not rate limiting"
    assert q2["status"] == "no_answer" and q2["answer_status"] == "silent"
    assert q2["candidate_said"] == ""


def test_analyze_v2_keeps_the_verbatim_block_and_adds_one_clause() -> None:
    assert p_analyze.PROMPT_VERSION_V2 == "analyze-v2.1"
    assert p_analyze.SYSTEM_V2 == p_analyze.SYSTEM + p_analyze.SPOKEN_FEEDBACK + (
        p_analyze.NO_ANSWER_CLAUSE
    )
    assert "never say the candidate was silent" in p_analyze.NO_ANSWER_CLAUSE


# ---- #11: a line interrupted in its first words was said ----------------------------------------

QLINE = "Walk me through how you would design a rate limiter for a public API, step by step."


@pytest.mark.parametrize("k", [1, 4, 10])
async def test_line_interrupted_after_k_words_is_delivered(h: Harness, k: int) -> None:  # noqa: F811
    await h.session.push(tool_call_msg("c1"), turn_complete())
    await h.bridge.send_tool_response("c1", QLINE, False)
    heard = " ".join(QLINE.split()[:k])
    await h.session.push(audio_msg(0.3 * k), out_tx(heard), interrupted())
    items = h.inbox_items()
    assert len([i for i in items if isinstance(i, SpeechStarted)]) == 1
    done = [i for i in items if isinstance(i, TurnComplete)][-1]
    assert done.delivered is True and done.interrupted and not done.missed_line
    assert h.call.state == "listening"  # the candidate is talking; nothing is still due
    await h.session.push(audio_msg(0.5), out_tx("Sure."), turn_complete())  # a later turn
    later = [i for i in h.inbox_items() if isinstance(i, TurnComplete)][-1]
    assert later.delivered is False and not later.missed_line  # no line pending any more


async def test_thanks_in_a_fresh_turn_is_still_an_acknowledgement(h: Harness) -> None:  # noqa: F811
    await h.session.push(tool_call_msg("c1"), turn_complete())
    await h.bridge.send_tool_response("c1", QLINE, False)
    await h.session.push(audio_msg(0.5), out_tx("Thanks."), turn_complete())
    done = [i for i in h.inbox_items() if isinstance(i, TurnComplete)][-1]
    assert done.delivered is False and done.missed_line  # the line is still due
    assert h.call.state == "thinking"
    await h.session.push(audio_msg(2.0), out_tx(QLINE), turn_complete())
    assert [i for i in h.inbox_items() if isinstance(i, TurnComplete)][-1].delivered is True


async def test_thanks_before_the_response_is_still_an_acknowledgement(h: Harness) -> None:  # noqa: F811
    line = "Thanks. " + QLINE  # starts with the same word
    await h.session.push(tool_call_msg("c1"), audio_msg(0.4))
    await h.bridge.send_tool_response("c1", line, False)
    await h.session.push(out_tx("Thanks."), turn_complete())
    done = [i for i in h.inbox_items() if isinstance(i, TurnComplete)]
    assert [t.delivered for t in done] == [False] and not done[0].missed_line


async def test_line_cut_short_without_interruption_keeps_the_rest_audible(h: Harness) -> None:  # noqa: F811
    await h.session.push(tool_call_msg("c1"), turn_complete())
    await h.bridge.send_tool_response("c1", QLINE, False)
    await h.session.push(audio_msg(0.6), out_tx("Walk me through"), turn_complete())
    assert [i for i in h.inbox_items() if isinstance(i, TurnComplete)][-1].delivered is True
    await h.session.push(audio_msg(2.0), out_tx("how you would design it."), turn_complete())
    assert h.bridge.off_script_turns == 0  # the rest is forwarded, not dropped


class LiveRun:
    """The real LiveBridge on a fake Live session, driving a real InterviewLoop."""

    def __init__(self, harness: Harness, brain: Any) -> None:
        self.h = harness
        self.brain = brain
        self.hooks = RecordingHooks()
        self.loop = brain_mod.InterviewLoop(harness.call, harness.bridge, brain, hooks=self.hooks)
        self.task = asyncio.create_task(self.loop.run())
        self.n = 0

    async def ask(self) -> str:
        """Live calls next_line; returns the line the loop sent back."""
        self.n += 1
        before = len(self.h.session.sent_tool_responses)
        await self.h.session.push(tool_call_msg(f"c{self.n}"), turn_complete())
        for _ in range(300):
            if len(self.h.session.sent_tool_responses) > before:
                break
            await asyncio.sleep(0.005)
        return str(self.h.session.sent_tool_responses[-1].response["say"])

    async def speak(self, say: str, *, interrupt_after: int | None = None) -> None:
        words = say.split() if interrupt_after is None else say.split()[:interrupt_after]
        end = turn_complete() if interrupt_after is None else interrupted()
        await self.h.session.push(audio_msg(0.3 * len(words)), out_tx(" ".join(words)), end)
        await settle(60)
        if interrupt_after is None:  # rtc reports the end of playback
            await self.h.call.inbox.put(PlaybackDone(turn=self.h.bridge.turn_log[-1]["turn"]))
            await settle(60)

    async def answer(self, text: str) -> None:
        self.h.call.answer_buffer.extend(PCM)
        await self.h.session.push(in_tx(text))

    async def result(self) -> str:
        return await asyncio.wait_for(self.task, 1.0)


@pytest.mark.parametrize("k", [1, 4, 10])
async def test_interrupted_question_is_not_repeated_and_the_answer_is_judged_next(
    h: Harness,  # noqa: F811
    k: int,
) -> None:
    brain = FakeBrain([brain_mod.NextLine(QLINE), brain_mod.NextLine("Thanks. Q2?")])
    r = LiveRun(h, brain)
    await settle(60)
    assert await r.ask() == QLINE
    await r.speak(QLINE, interrupt_after=k)
    await r.answer("I would use a token bucket per API key.")
    assert await r.ask() == "Thanks. Q2?"  # judged as the answer; the line is not re-delivered
    assert len(brain.calls) == 2 and brain.calls[1]["words"] > 0
    await asyncio.sleep(0.15)  # past the re-prompt grace
    assert REPROMPT not in h.session.sent_text and r.loop.timings.redeliveries == 0
    await h.call.inbox.put(ClientEnd())
    await r.result()


async def test_interrupted_feedback_completes_at_once_through_the_real_bridge(
    h: Harness,  # noqa: F811
) -> None:
    """BUGS.md #11 (interview b3740eac): the feedback is interrupted after four words."""
    fake.push(AnalysisOutput(summary="s", spoken_feedback=SPOKEN))
    r = LiveRun(h, new_brain(n=1))
    await settle(60)
    await r.speak(await r.ask())  # opening
    await r.answer("I'm a software engineer.")
    await r.speak(await r.ask())  # intro → question 1
    await r.answer("A token bucket.")
    await r.speak(await r.ask())  # closing
    for _ in range(200):
        if "[feedback ready]" in h.session.sent_text:
            break
        await asyncio.sleep(0.01)
    feedback = await r.ask()
    assert feedback.startswith("Your overall score is")
    await r.speak(feedback, interrupt_after=4)
    assert await r.result() == "COMPLETE"  # at once, not via re-prompts and the give-up path
    assert REPROMPT not in h.session.sent_text
    assert r.loop.timings.line_reprompts == 0 and r.loop.timings.lines_given_up == 0
    assert len(r.hooks.reports) == 1 and r.hooks.statuses[-1] == ("COMPLETE", True)
