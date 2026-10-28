"""AMI-30 (docs/interview-stages.md): intro → questions → feedback, the candidate profile, answer
notes and the context-carrying prompts; plus the Manager's tasks A (name from a known source),
D (429 backoff on the same model, no speculative Flow in fresh mode) and E (End promptly)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from app.brain import FEEDBACK_FALLBACK, Brain, InterviewLoop, NextLine, State, first_name
from app.call import (
    Call,
    ClientEnd,
    InactivityClock,
    InputTranscript,
    PlaybackDone,
    SpeechStarted,
    ToolCall,
    TurnComplete,
)
from app.config import get_settings
from app.lm import client as lm
from app.lm.client import LMError
from app.lm.flow import enforce_ack_limit
from app.lm.grade import AnswerTiming, TranscriptChunk
from app.models import (
    AnalysisOutput,
    CandidateProfile,
    CheckOutput,
    FlowOutput,
    IntroBlock,
    IntroCheckOutput,
    IntroProfile,
    QuestionBank,
    load_bank,
    load_rubric,
    render_template,
)
from app.routes.call import account_name
from tests.fakes import lm as fake
from tests.fakes.ws import FakeBridge
from tests.test_interview_loop import FakeBrain, H, settle

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
PCM = b"\x00\x01" * 16000
INTRO = IntroBlock(
    opening="Hi{name_clause}, thanks for joining. I'll ask you {question_count} questions.",
    question="To begin, tell me about yourself.",
    max_followups=2,
)


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    monkeypatch.setenv("FLOW_PROMPT", "v4")
    monkeypatch.setenv("CHECK_PROMPT", "v3")
    get_settings.cache_clear()
    fake.reset()
    yield
    fake.reset()
    get_settings.cache_clear()


def staged_bank(n: int | None = None) -> QuestionBank:
    """The backend sample bank (its rubric matches the fake grader) with an intro block."""
    b = load_bank(SAMPLES / "bank.json")
    qs = b.questions if n is None else b.questions[:n]
    return b.model_copy(update={"intro": INTRO, "questions": qs, "closing": "Done{name_clause}."})


def new_brain(name: str | None = "Hussain Khan", n: int | None = None) -> Brain:
    return Brain(staged_bank(n), load_rubric(SAMPLES / "rubric.json"), candidate_name=name)


def timing(*texts: str) -> AnswerTiming:
    return AnswerTiming(
        question_asked_at=0.0,
        chunks=[TranscriptChunk(text=t, at=float(i)) for i, t in enumerate(texts, 1)],
    )


def prompts(schema: str) -> list[str]:
    return [c["parts"][0] for c in fake.calls if c["schema"] == schema]


def intro_out(action: str = "done", say: str = "", **profile: Any) -> IntroCheckOutput:
    return IntroCheckOutput(reason="r", profile=IntroProfile(**profile), action=action, say=say)


# ---- stages and the intro ------------------------------------------------------------------


async def test_opening_uses_the_account_name_and_question_count() -> None:
    b = Brain(
        load_bank(SAMPLES / "general-bank-v2.json"),
        load_rubric(SAMPLES / "general-rubric.json"),
        candidate_name="Hussain Khan",
    )
    line = await b.next_line(b"")
    assert line.kind == "greeting" and b.state == State.INTRO and b.stage == "intro"
    assert line.say.startswith("Hi, Hussain, thanks for joining.")
    assert "I'll ask you four questions" in line.say and line.say.endswith(b.bank.intro.question)
    assert fake.calls == []  # no model call for the opening


async def test_bank_without_intro_behaves_as_before() -> None:
    b = Brain(load_bank(SAMPLES / "bank.json"), load_rubric(SAMPLES / "rubric.json"))
    line = await b.next_line(b"")
    assert b.state == State.SESSION and b.stage == "questions" and not b.staged
    assert line.say == f"{b.bank.greeting} {b.bank.questions[0].text}"


async def test_intro_ask_then_done_into_question_one_with_flow_v4() -> None:
    b = new_brain()
    await b.next_line(b"")
    fake.push(
        intro_out(
            "ask",
            "What kind of role are you preparing for?",
            current_role="Software engineer",
            notable_work=["HR modules for hospitals"],
        )
    )
    a1 = "I'm a software engineer and I built HR modules for hospitals."
    line = await b.next_line(PCM, transcript_words=12, timing=timing(a1))
    assert line.kind == "intro" and line.say == "What kind of role are you preparing for?"
    assert b.state == State.INTRO
    fake.push(intro_out("done", target_role="Backend role"))
    fake.push(FlowOutput(say="You mentioned the HR modules. How would you design a rate limiter?"))
    a2 = "A backend role."
    line = await b.next_line(PCM, transcript_words=3, timing=timing(a2))
    assert line.kind == "question" and b.state == State.SESSION and b.stage == "questions"
    assert b.questions[0].question.id == "rate-limiter"
    assert b.profile.current_role == "Software engineer" and b.profile.target_role == "Backend role"
    assert b.profile.notable_work == ["HR modules for hospitals"]
    flow = prompts("FlowOutput")[-1]
    assert (
        "current_role: Software engineer" in flow
        and "notable_work: HR modules for hospitals" in flow
    )
    assert f'"{a1} {a2}"' in flow  # the whole intro answer is the latest answer
    assert "Next question to ask (keep its meaning): How would you design a rate limiter" in flow
    # spacing: the opening used the name, then the intro follow-up: the name is not given here
    assert "Candidate's name: not given" in flow
    intro_check = prompts("IntroCheckOutput")[0]
    assert "Candidate's name from their account: Hussain" in intro_check
    d = b.timings.decisions[-1]
    assert d.stage == "intro" and d.anchored is True and "modules" in d.anchor_words


async def test_intro_followup_limit() -> None:
    b = new_brain()
    await b.next_line(b"")
    for _ in range(3):
        fake.push(intro_out("ask", "Tell me more?"))
    kinds = []
    for i in range(3):
        if i == 2:
            fake.push(FlowOutput(say="How would you design a rate limiter?"))
        line = await b.next_line(PCM, transcript_words=5, timing=timing(f"answer {i}"))
        kinds.append(line.kind)
    assert kinds == ["intro", "intro", "question"]  # max_followups=2, the third is forced done
    assert "Follow-ups left: 0" in prompts("IntroCheckOutput")[-1]


def test_profile_merge_never_drops_fields_and_the_account_name_wins() -> None:
    p = CandidateProfile(
        name="Hussain", name_source="account", current_role="Engineer", notable_work=["HR modules"]
    )
    q = p.merged(
        CandidateProfile(
            name="Hassan", industry="Healthcare", notable_work=["hr modules", "Cloud migration"]
        )
    )
    assert q.name == "Hussain" and q.name_source == "account"
    assert q.current_role == "Engineer" and q.industry == "Healthcare"
    assert q.notable_work == ["HR modules", "Cloud migration"]
    # AMI-32: the name is mandatory and comes from the account; the intro never supplies one.
    r = CandidateProfile().merged(CandidateProfile(name="Hassan"))
    assert r.name is None and r.name_source is None
    assert q.filled_fields() == ["name", "current_role", "industry", "notable_work"]


async def test_a_name_heard_in_the_intro_is_never_used() -> None:
    """AMI-32: no intro-sourced name (Live mishears names; the account name is mandatory)."""
    b = new_brain(name="Hussain Khan")
    await b.next_line(b"")
    fake.push(intro_out("done", name="Hassan", current_role="Engineer"))
    await b.next_line(PCM, transcript_words=5, timing=timing("I'm Hassan, an engineer."))
    assert b.profile.name == "Hussain" and b.profile.name_source == "account"
    assert "Candidate's name from their account: Hussain" in prompts("IntroCheckOutput")[-1]
    assert "Hassan" not in prompts("FlowOutput")[-1].split("Candidate's name:")[1].split("\n")[0]


# ---- questions: notes and context ----------------------------------------------------------


async def test_check_note_is_stored_and_fed_forward() -> None:
    b = new_brain()
    await b.next_line(b"")
    fake.push(intro_out("done", current_role="Software engineer"))
    await b.next_line(PCM, transcript_words=5, timing=timing("I'm a software engineer."))
    fake.push(
        CheckOutput(
            reason="r",
            relevant=True,
            action="follow_up",
            say="Which store would you use, Hussain?",
            note="Uses a token bucket per API key.",
        )
    )
    line = await b.next_line(PCM, transcript_words=8, timing=timing("A token bucket per key."))
    assert line.kind == "follow_up" and line.say == "Which store would you use?"  # name removed
    fake.push(
        CheckOutput(
            reason="r", relevant=True, action="move_on", say="", note="Shares counters in Redis."
        )
    )
    await b.next_line(PCM, transcript_words=4, timing=timing("Redis, shared."))
    check2 = prompts("CheckOutput")[-1]
    assert check2.startswith(
        "What the candidate has told you so far:\ncurrent_role: Software engineer"
    )
    assert "- Q1 (rate-limiter): Uses a token bucket per API key." in check2
    flow_q2 = prompts("FlowOutput")[-1]
    assert '"A token bucket per key. Redis, shared."' in flow_q2  # follow-up answer included
    assert b.questions[0].notes == ["Uses a token bucket per API key.", "Shares counters in Redis."]
    fake.push(CheckOutput(reason="r", relevant=True, action="move_on", say="", note="Q2 note."))
    await b.next_line(PCM, transcript_words=4, timing=timing("Idempotency keys."))
    flow_q3 = prompts("FlowOutput")[-1]
    assert (
        "- Q1 (rate-limiter): Uses a token bucket per API key. Shares counters in Redis." in flow_q3
    )
    assert "Candidate's name: Hussain" in flow_q3  # three lines since the opening


async def test_intro_is_not_graded() -> None:
    b = new_brain(n=1)
    await b.next_line(b"")
    await b.next_line(PCM, transcript_words=5, timing=timing("about me"))
    await b.next_line(PCM, transcript_words=5, timing=timing("token bucket"))
    report = await b.finish("i1")
    assert [q.question_id for q in report.questions] == ["rate-limiter"]
    assert len(prompts("GradeOutput")) == 1


# ---- feedback --------------------------------------------------------------------------------


async def _to_closing(b: Brain) -> NextLine:
    await b.next_line(b"")
    await b.next_line(PCM, transcript_words=5, timing=timing("about me"))
    return await b.next_line(PCM, transcript_words=5, timing=timing("token bucket"))


async def test_feedback_line_uses_the_backend_score() -> None:
    b = new_brain(n=1)
    closing = await _to_closing(b)
    assert closing.kind == "closing" and not closing.end and b.state == State.ANALYZING
    assert closing.say in ("Done, Hussain.", "Done.")
    assert (await b.next_line(PCM, transcript_words=2, timing=timing("hm"))).say == ""  # not yet
    spoken = "Hussain, that went well. Your full report is on screen now."
    fake.push(AnalysisOutput(summary="s", spoken_feedback=spoken))
    line = await b.prepare_feedback("i1")
    assert b.report_ready is not None and b.report_ready.overall_score is not None
    assert line == f"Your overall score is {b.report_ready.overall_score:.1f} out of 5. {spoken}"
    fb = await b.next_line(b"", transcript_words=0)
    assert fb.kind == "feedback" and fb.end and fb.say == line and b.state == State.FEEDBACK
    analyze = [
        c
        for c in fake.calls
        if c["schema"] in ("AnalysisOutput", "AnalysisV4Output", "AnalysisV5Output")
    ][-1]
    assert (
        "spoken_feedback" in analyze["system"]
        and '"candidate_name": "Hussain"' in analyze["parts"][0]
    )
    assert await b.finish("i1") is b.report_ready and b.state == State.COMPLETE


async def test_feedback_fallback_when_the_analysis_fails() -> None:
    b = new_brain(n=1)
    await _to_closing(b)
    fake.push(LMError("down"), schema=AnalysisOutput)
    assert await b.prepare_feedback("i1") == FEEDBACK_FALLBACK


class DeliveryBridge(FakeBridge):
    reports_delivery = True


async def test_loop_runs_intro_questions_feedback_with_the_clock_off_after_closing() -> None:
    call = Call("i1", "u1", InactivityClock(0.3, 0.6))
    bridge = DeliveryBridge(call)
    brain = new_brain(n=1)
    fake.push(
        AnalysisOutput(
            summary="s", spoken_feedback="Hussain, good work. Your full report is on screen now."
        )
    )
    loop = InterviewLoop(call, bridge, brain)
    task = asyncio.create_task(loop.run())
    bridge.connected.set()
    await settle()

    async def push(*evs: Any) -> None:
        for e in evs:
            await call.inbox.put(e)
        await settle(60)

    async def spoken(turn: int) -> None:
        await push(
            SpeechStarted(turn=turn),
            TurnComplete("x", spoke=True, turn=turn, delivered=True),
            PlaybackDone(turn=turn),
        )

    await push(ToolCall("c1"))  # opening
    await spoken(1)
    call.answer_buffer.extend(PCM)  # mic audio (the bridge keeps it in real calls)
    await push(InputTranscript("I'm a software engineer.", at=1.0), ToolCall("c2"))  # intro
    await spoken(2)
    call.answer_buffer.extend(PCM)
    await push(InputTranscript("A token bucket.", at=2.0), ToolCall("c3"))  # Q1 → closing
    await spoken(3)
    assert not call.clock.running  # clock off from the closing line
    for _ in range(100):
        if "[feedback ready]" in bridge.sent_text:
            break
        await asyncio.sleep(0.01)
    assert "[feedback ready]" in bridge.sent_text
    await asyncio.sleep(0.7)  # past the cancel time: no nudge, no CANCELLED
    assert not task.done() and "[silent 60s]" not in bridge.sent_text
    await push(ToolCall("c4"))
    say = bridge.tool_responses[-1]
    assert say[1].startswith("Your overall score is") and say[2] is True
    await spoken(4)
    assert await asyncio.wait_for(task, 2) == "COMPLETE"
    stages = []
    while not call.to_client.empty():
        e = call.to_client.get_nowait()
        if isinstance(e, dict) and e.get("event") == "stage":
            stages.append(e["stage"])
    assert stages == ["intro", "questions", "feedback"]
    assert set(brain.timings.stages) == {"intro", "questions", "feedback"}


# ---- task E: End promptly ---------------------------------------------------------------------


class SlowAbandon(FakeBrain):
    def __init__(self) -> None:
        super().__init__()
        self.release = asyncio.Event()

    async def abandon(self, status: str) -> None:
        self.abandoned = status
        await self.release.wait()  # grading still saving


async def test_end_sends_ended_before_grading_finishes() -> None:
    h = await H(SlowAbandon()).started()
    await h.push(ToolCall("c1"), ClientEnd())
    await settle(60)
    assert {"event": "ended", "status": "ABORTED"} in h.events()
    assert not h.task.done() and h.hooks.statuses[-1] == ("ABORTED", True)
    h.brain.release.set()
    assert await h.result() == "ABORTED"


# ---- task D: rate limits -----------------------------------------------------------------------


class RateLimited(Exception):
    code = 429


@pytest.fixture
def real_path(monkeypatch):
    """The real retry loop with `_once` scripted (no network) and the backoff sleeps recorded."""
    monkeypatch.setenv("LM_FAKE", "0")
    get_settings.cache_clear()
    slept: list[float] = []

    async def no_sleep(s: float) -> None:
        slept.append(s)

    monkeypatch.setattr(lm, "_sleep", no_sleep)
    return slept


@pytest.fixture
def with_fallback(real_path, monkeypatch):
    """LM_FALLBACK_MODEL set explicitly (off by default)."""
    monkeypatch.setenv("LM_FALLBACK_MODEL", "fallback-model")
    get_settings.cache_clear()
    return real_path


def _script(monkeypatch, outcomes: list[Any]) -> list[dict[str, Any]]:
    seen: list[dict[str, Any]] = []

    async def once(
        system, parts, schema, temperature, thinking_budget=None, *, model=None, location=None
    ):
        seen.append({"model": model, "location": location})
        out = outcomes.pop(0)
        if isinstance(out, Exception):
            raise out
        return out, lm._Usage(prompt_tokens=1, thought_tokens=0, output_tokens=1)

    monkeypatch.setattr(lm, "_once", once)
    return seen


def test_no_fallback_model_by_default() -> None:
    assert get_settings().LM_FALLBACK_MODEL == ""


async def test_one_429_retries_the_same_model_after_a_short_backoff(real_path, monkeypatch) -> None:
    seen = _script(monkeypatch, [RateLimited("429"), FlowOutput(say="ok")])
    stats = lm.start_rate_limit_stats()
    out, t = await lm.call_timed("s", ["x"], FlowOutput, 0.2)
    assert out.say == "ok" and t.rate_limited == 1 and t.model == get_settings().LM_MODEL
    assert [s["model"] for s in seen] == [get_settings().LM_MODEL] * 2
    assert 0.4 <= real_path[0] <= 0.6 and stats["rate_limited_429"] == 1


async def test_429s_never_switch_model_by_default(real_path, monkeypatch) -> None:
    """Exponential backoff with jitter on LM_MODEL; no other model or location, ever."""
    seen = _script(monkeypatch, [RateLimited("429")] * 3 + [FlowOutput(say="ok")])
    stats = lm.start_rate_limit_stats()
    out, t = await lm.call_timed("s", ["x"], FlowOutput, 0.2)
    model = get_settings().LM_MODEL
    assert out.say == "ok" and t.model == model and t.rate_limited == 3
    assert seen == [{"model": model, "location": None}] * 4
    assert [round(w / b, 1) for w, b in zip(real_path, (0.5, 1.0, 2.0), strict=True)] == [
        pytest.approx(1.0, abs=0.21)
    ] * 3  # 0.5 s, 1 s, 2 s, each ±20 %
    assert stats["rate_limited_429"] == 3 and stats["fallback_model_calls"] == 0


async def test_429s_give_up_after_the_retry_limit_on_the_same_model(real_path, monkeypatch) -> None:
    n = get_settings().LM_RATE_LIMIT_MAX_RETRIES
    seen = _script(monkeypatch, [RateLimited("429")] * (n + 1))
    with pytest.raises(LMError):
        await lm.call_timed("s", ["x"], FlowOutput, 0.2)
    assert {s["model"] for s in seen} == {get_settings().LM_MODEL} and len(seen) == n + 1
    assert max(real_path) <= get_settings().LM_RATE_LIMIT_BACKOFF_MAX_S * 1.2


async def test_429_retries_stay_within_the_deadline(real_path, monkeypatch) -> None:
    seen = _script(monkeypatch, [RateLimited("429"), FlowOutput(say="late")])
    with pytest.raises(LMError):
        await lm.call_timed("s", ["x"], FlowOutput, 0.2, timeout_s=1.2)  # no room for a retry
    assert len(seen) == 1 and real_path == []


async def test_explicit_fallback_model_after_a_second_429(with_fallback, monkeypatch) -> None:
    seen = _script(monkeypatch, [RateLimited("429"), RateLimited("429"), FlowOutput(say="fb")])
    stats = lm.start_rate_limit_stats()
    out, t = await lm.call_timed("s", ["x"], FlowOutput, 0.2)
    assert out.say == "fb" and t.model == "fallback-model" and t.rate_limited == 2
    assert seen[-1] == {"model": "fallback-model", "location": "global"}
    assert stats == {"rate_limited_429": 2, "fallback_model_calls": 1, "fallback_model_ok": 1}


async def test_429_on_the_explicit_fallback_too_raises(with_fallback, monkeypatch) -> None:
    _script(monkeypatch, [RateLimited("429")] * 3)
    with pytest.raises(LMError):
        await lm.call_timed("s", ["x"], FlowOutput, 0.2)


def test_rate_limit_detection() -> None:
    assert lm.is_rate_limit(RateLimited())
    assert lm.is_rate_limit(Exception("429 RESOURCE_EXHAUSTED. {'error': ...}"))
    assert not lm.is_rate_limit(Exception("500 INTERNAL"))


# ---- task A: the name comes from a known source -------------------------------------------------


def test_account_name_from_token_claims() -> None:
    assert account_name({"user_metadata": {"full_name": "Hussain Khan"}}) == "Hussain Khan"
    assert account_name({"user_metadata": {"name": "Ali"}}) == "Ali"
    assert account_name({"user_metadata": {}}) is None and account_name({}) is None
    assert first_name("  Hussain Khan ") == "Hussain" and first_name("<script>") == "script"
    assert first_name("") is None


def test_name_is_stripped_where_not_allowed() -> None:
    b = new_brain()
    assert b._strip_name("Which store would you use, Hussain?") == "Which store would you use?"
    assert b._strip_name("Hussain, tell me about a mistake.") == "Tell me about a mistake."
    assert b._strip_name("Tell me about a mistake.") == "Tell me about a mistake."


async def test_name_ignored_once_the_interview_started() -> None:
    b = new_brain(name=None)
    await b.next_line(b"")
    b.set_candidate_name("Late")
    assert b.profile.name is None


async def test_dev_room_hello_sets_the_name_before_the_greeting() -> None:
    from app.routes._session import _reader

    class Ws:
        def __init__(self) -> None:
            self.msgs = [
                {
                    "type": "websocket.receive",
                    "text": json.dumps({"event": "hello", "name": "Hussain Khan"}),
                },
                {"type": "websocket.disconnect"},
            ]

        async def receive(self) -> dict[str, Any]:
            return self.msgs.pop(0)

    b = new_brain(name=None)
    call = Call("i1", "u1", InactivityClock(60, 120))
    await _reader(Ws(), call, {}, b)  # type: ignore[arg-type]
    assert b.profile.name == "Hussain" and b.profile.name_source == "account"


# ---- templates and the acknowledgement limit ----------------------------------------------------


def test_templates_render_name_clause_and_count() -> None:
    assert render_template("Hi{name_clause}.", name="Hussain") == "Hi, Hussain."
    assert render_template("Hi{name_clause}.", name=None) == "Hi."
    assert render_template("{question_count} questions", question_count=4) == "four questions"
    with pytest.raises(ValueError):
        IntroBlock(opening="Hi {who}", question="q")


def test_flow_v4_acknowledgement_is_three_words() -> None:
    assert enforce_ack_limit("Thanks for sharing that. Q?", max_words=3) == (
        "Thanks. Q?",
        "trimmed",
    )
    assert enforce_ack_limit("Thanks for sharing. Q?", max_words=3) == (
        "Thanks for sharing. Q?",
        None,
    )


# ---- no real model calls from tests or test-mode servers ---------------------------------------


def test_tests_cannot_build_a_vertex_client() -> None:
    from google import genai

    with pytest.raises(RuntimeError, match="must not reach Vertex"):
        genai.Client(vertexai=True, project="p", location="global")


async def test_live_is_refused_under_lm_fake_without_the_owner_flag(monkeypatch) -> None:
    from app.live.session import default_connect

    get_settings.cache_clear()
    connect = default_connect(get_settings())  # LM_FAKE=1, ALLOW_REAL_MODEL_CALLS=0 (conftest)
    with pytest.raises(RuntimeError, match="ALLOW_REAL_MODEL_CALLS"):
        async with connect({}):
            pass
