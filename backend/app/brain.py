"""The Brain: state machine, Check ∥ Flow, the decision table, grading, scoring, analysis.

Shared by the CLI (text-only, from clips) and the server (behind Live's `next_line` tool).
"""

from __future__ import annotations

import asyncio
import contextlib
import difflib
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol

from app import interview_log, scoring
from app.call import (
    Call,
    ClientEnd,
    FeedbackReady,
    InputTranscript,
    LiveError,
    MicActivity,
    PlaybackDone,
    SocketClosed,
    SpeechStarted,
    ToolCall,
    TurnComplete,
)
from app.config import get_settings
from app.delivery import delivery_summary
from app.hooks import Hooks, NullHooks
from app.live.session import BEGIN_TEXT, FEEDBACK_READY_TEXT, REPROMPT_TEXT, SILENT_TEXT
from app.lm.analyze import ANALYSIS_RETRIES, analysis_budget_s, run_analyze_timed
from app.lm.check import run_check_input
from app.lm.client import LMError, LMTiming, start_rate_limit_stats
from app.lm.flow import ACK_MAX_WORDS, enforce_ack_limit, name_first, run_flow_input
from app.lm.grade import AnswerTiming, TranscriptChunk, run_grade_timed
from app.lm.grade import metrics as delivery_metrics
from app.lm.intro import run_intro_check
from app.lm.prompts import VERSIONS
from app.log import get_logger
from app.models import (
    AnalysisOutput,
    CandidateProfile,
    CheckOutput,
    FlowOutput,
    GradeOutput,
    Question,
    QuestionBank,
    QuestionResult,
    Report,
    Rubric,
    lowest_grade,
    render_template,
)
from app.progress import (
    MAX_OTHER_SESSIONS,
    compute_deltas,
    prompt_attempts,
    prompt_earlier_sessions,
    prompt_other_sessions,
    prompt_previous_improvements,
)
from app.timings import Decision, Timings
from app.tracks import open_areas

log = get_logger("brain")
NUDGE_LINE = "Take your time. Are you still there?"
MAX_CLARIFY = 2
PCM_BYTES_PER_SECOND = 16000 * 2
RAW_LEAD_IN = "Okay. "  # neutral lead-in when the bank's raw question text is spoken
MAX_LINE_REPROMPTS = 2  # BUGS.md #8: re-prompts for a line Live did not speak, then fall back
MISSED_LINE_GRACE_S = 2.0  # Live often speaks the line in the next turn: wait this long first
REPROMPT_WAIT_S = 8.0  # after a re-prompt: no line started this long counts as another miss
FEEDBACK_COMPLETE_SLACK_S = 5.0  # BUGS.md #7: COMPLETE this long after the feedback's playback
# docs/interview-stages.md §4.5: the line when the final analysis fails.
FEEDBACK_FALLBACK = (
    "I couldn't put the spoken feedback together this time. Your scores and full report are on "
    "screen now."
)
FLOW_V4_ACK_MAX_WORDS = 3  # flow-v4: "at most three neutral words"
_STOPWORDS = frozenset(
    """a about above after again all also am an and any are as at be because been before being
    between both but by can could did do does doing done during each few for from further get
    got had has have having he her here hers him his how i if in into is it its just like made
    make me more most my no not now of off on once only or other our out over own really same
    she should so some such than that the their them then there these they this those through
    to too under until up very was we were what when where which while who why will with would
    you your yours tell time times describe explain happened handled handle faced face share
    thanks thank okay got one way still thinking mentioned something anything work worked
    working about kind role next question answer recent recently interested looking""".split()
)


def content_words(text: str) -> set[str]:
    """Lower-case words of 4+ letters that are not stopwords (for the `anchored` judgement)."""
    return {w for w in re.findall(r"[a-z][a-z'-]{3,}", text.lower()) if w not in _STOPWORDS}


def anchor_overlap(line: str, context: str, question: str) -> list[str]:
    """Words of the spoken line that come from what the candidate told the interviewer and not
    from the bank question itself (docs/interview-stages.md §5: `anchored`)."""
    return sorted((content_words(line) & content_words(context)) - content_words(question))


ECHO_RATIO = 0.8  # BUGS.md #6: a transcript this close to the interviewer's last line is an echo


def _norm_words(text: str) -> list[str]:
    return re.sub(r"[^a-z0-9' ]+", " ", text.lower()).split()


def detect_echo(transcript: str | None, line: str | None) -> tuple[str | None, str | None]:
    """BUGS.md #6 (dev-b434f443): Live's input transcription sometimes returns the interviewer's
    own last line as the candidate's words. Returns (transcript to use, kind):
    - kind "full": the transcript is the line (normalised difflib ratio >= 0.8, or 80 % of its
      words are the line's and it is not much longer); the transcript is unusable (None);
    - kind "prefix": the line, then a real answer; the echoed opening is stripped;
    - kind None: a genuine answer, unchanged (sharing a few words is normal)."""
    if not transcript or not transcript.strip() or not line or not line.strip():
        return transcript, None
    tw, lw = _norm_words(transcript), _norm_words(line)
    if not tw or not lw:
        return transcript, None
    ts, ls = " ".join(tw), " ".join(lw)
    if len(tw) > len(lw) + 1:
        # A leading echo followed by the real answer: keep the answer.
        tokens = transcript.split()
        best_k, best = 0, 0.0
        for k in range(max(1, len(lw) - 2), min(len(tokens), len(lw) + 3) + 1):
            head = " ".join(w for t in tokens[:k] for w in _norm_words(t))
            r = difflib.SequenceMatcher(None, head, ls).ratio()
            if r > best:
                best_k, best = k, r
        rest = " ".join(tokens[best_k:]).strip()
        if best >= ECHO_RATIO and len(rest.split()) >= 2:
            return rest, "prefix"
    if difflib.SequenceMatcher(None, ts, ls).ratio() >= ECHO_RATIO:
        return None, "full"
    if 4 <= len(tw) <= 1.3 * len(lw):
        shared = len(set(tw) & set(lw)) / len(set(tw))
        if shared >= ECHO_RATIO:
            return None, "full"
    return transcript, None


def first_name(name: str | None) -> str | None:
    """A spoken first name from an account or form value; None if nothing usable."""
    if not name:
        return None
    cleaned = re.sub(r"[^\w '\-]", " ", name, flags=re.UNICODE).strip()
    parts = cleaned.split()
    if not parts:
        return None
    return parts[0][:40]


def is_bare_ack(text: str) -> bool:
    """A short acknowledgement turn such as "Thanks." or "Okay, great." (no question in it)."""
    return "?" not in text and len(text.split()) <= 4


def strip_greeting(spoken: str, question: str) -> str:
    """The question part of the greeting turn ("<greeting> <question 1>"), as Live spoke it.

    Tries every sentence start in the spoken text and keeps the suffix closest to the bank's
    question; falls back to the bank's text when nothing resembles it.
    """
    starts = [0] + [i + 1 for i, ch in enumerate(spoken) if ch in ".!?" and i + 1 < len(spoken)]
    best, best_ratio = question, 0.0
    target = question.lower()
    for i in starts:
        tail = spoken[i:].strip()
        if not tail:
            continue
        ratio = difflib.SequenceMatcher(None, tail.lower(), target, autojunk=False).ratio()
        if ratio > best_ratio:
            best, best_ratio = tail, ratio
    return best if best_ratio >= 0.6 else question


def _drop_task_result(t: asyncio.Task[Any]) -> None:
    """Retrieve a background task's outcome so an unused failure is not reported as unhandled."""
    if not t.cancelled():
        t.exception()


def _ready_line(t: asyncio.Task[tuple[FlowOutput, LMTiming, str]] | None) -> FlowOutput | None:
    """A finished speculative Flow's output, without waiting for it."""
    if t is None or not t.done() or t.cancelled() or t.exception() is not None:
        return None
    out = t.result()[0]
    return out if out.say.strip() else None


class State(StrEnum):
    GREETING = "GREETING"
    INTRO = "INTRO"  # AMI-30: builds the candidate profile (banks with an `intro` block)
    SESSION = "SESSION"
    ANALYZING = "ANALYZING"
    FEEDBACK = "FEEDBACK"  # AMI-30: the spoken feedback line
    COMPLETE = "COMPLETE"
    CANCELLED = "CANCELLED"
    ABORTED = "ABORTED"
    FAILED = "FAILED"


@dataclass
class NextLine:
    say: str
    end: bool = False
    # Which branch produced the line; shown to the client as {event:"say", text, kind}:
    # greeting | opening | question | follow_up | clarify | nudge | closing | feedback | empty.
    # "echo" (BUGS.md #14, empty say) stays between the Brain and the InterviewLoop.
    kind: str = "question"


@dataclass
class _QState:
    position: int  # 1-based
    question: Question
    asked_text: str  # planned text until record_asked_text() overwrites it
    followups: list[str] = field(default_factory=list)
    clarifies: int = 0
    kept_clips: list[bytes] = field(default_factory=list)
    timing: AnswerTiming = field(default_factory=lambda: AnswerTiming(question_asked_at=0.0))
    result: QuestionResult | None = None
    task: asyncio.Task[None] | None = None
    # timings for the log and the CLI table (ms); one entry per next_line round / grading
    check_ms: list[int] = field(default_factory=list)
    flow_ms: list[int] = field(default_factory=list)
    grade_ms: int | None = None
    # Speculative Flow (AMI-25): started when the question opens. With FLOW_MODE=fresh (AMI-28)
    # it is only the fallback when the fresh Flow misses the decision deadline.
    spec_flow: asyncio.Task[tuple[FlowOutput, LMTiming, str]] | None = None
    # AMI-28: Live's transcripts of this question's kept answers (main answer, then follow-up
    # answers), recorded when each decision commits, so Flow's "Earlier answers" never waits
    # for grading. A finished grading transcript is preferred when there is one.
    answer_texts: list[str] = field(default_factory=list)
    # AMI-30: every committed transcript of this question (relevant or not), Check's notes,
    # and the interviewer line the next answer responds to.
    said: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    close_reason: str = ""  # Check's reason for the decision that closed the question


@dataclass
class _PendingDecision:
    """A decision whose line has not been spoken yet (AMI-27). Nothing in the question state
    has changed; `Brain.commit_pending()` applies it, `Brain.discard_pending()` drops it."""

    q: _QState
    nxt: Question | None
    action: str
    say: str
    answer_pcm: bytes
    relevant: bool
    check_ms: int
    flow_ms: int
    timing: AnswerTiming | None
    line: NextLine
    decision: Decision
    transcript: str | None = None  # Live's transcript of the answer this decision judged
    note: str = ""  # check-v3's factual note about this answer
    reason: str = ""  # Check's reason (kept for the analysis, BUGS.md #9)


@dataclass
class _PendingIntro:
    """An intro-stage decision (AMI-30), applied when its line starts being spoken."""

    profile: CandidateProfile
    action: str  # "ask" | "done"
    asked: str
    transcript: str
    line: NextLine
    decision: Decision


class Brain:
    def __init__(
        self,
        bank: QuestionBank,
        rubric: Rubric,
        *,
        candidate_name: str | None = None,
        candidate_first_name: str | None = None,
        feedback_stage: bool | None = None,
        previous_attempts: list[dict[str, Any]] | None = None,
        earlier_sessions: list[dict[str, Any]] | None = None,
    ) -> None:
        self.bank = bank
        self.rubric = rubric
        self.weights = scoring.normalise_weights(rubric)
        self._t0 = time.perf_counter()
        self.stage_times: dict[str, int] = {}
        self._state = State.GREETING
        self.questions: list[_QState] = []
        self._pending: str | None = None  # "question" | "followup" | "clarify" | None
        self.on_question_graded: Callable[[QuestionResult], Awaitable[None]] | None = None
        self.analysis_ms: int | None = None
        # BUGS.md #15: the last final analysis failed (the report holds the fallback text); the
        # InterviewLoop then calls `retry_analysis` once after the call.
        self.analysis_failed = False
        self._report_spoken = False  # which analysis the report was computed with
        self.timings = Timings()
        # AMI-27: when True (set by the InterviewLoop), a decision is returned as pending and
        # applied only when its line starts being spoken (`commit_pending`), so a split answer
        # can be re-judged whole. The CLI leaves it False: decisions apply at once.
        self.defer_commit = False
        self._uncommitted: _PendingDecision | _PendingIntro | None = None
        # AMI-30 (docs/interview-stages.md): intro → questions → feedback when the bank has an
        # `intro` block; banks without it run exactly as before. AMI-37: sessions built from an
        # interview have no intro but keep the spoken feedback (`feedback_stage=True`).
        # AMI-41: the candidate's earlier completed attempts at this interview, oldest first.
        self.previous_attempts = list(previous_attempts or [])
        # AMI-45: every earlier completed session of the user (any interview), newest first,
        # already capped by the loader; AMI-44's "other sessions" are derived from it for v5.
        self.earlier_sessions = list(earlier_sessions or [])
        recent_same = {e["session_id"] for e in self.previous_attempts[-3:]}
        self.other_sessions = [
            e for e in self.earlier_sessions if e["session_id"] not in recent_same
        ][:MAX_OTHER_SESSIONS]
        self.interview_id: Any = None  # the template's id, for "same_interview" (set by /ws/call)
        self.has_intro = bank.intro is not None
        self.staged = self.has_intro if feedback_stage is None else feedback_stage
        self.profile = CandidateProfile()
        if candidate_first_name:
            self.set_candidate_name(candidate_first_name, is_first_name=True)
        else:
            self.set_candidate_name(candidate_name)
        self._intro_asked: list[str] = []  # the intro question, then intro follow-ups
        self._intro_said: list[str] = []  # the candidate's intro answers (transcripts)
        self._intro_followups = 0
        self._lines_since_name = 10**6  # interviewer lines since the name was last used
        self._last_line: str | None = None  # the interviewer's last spoken line (echo guard)
        self.report_ready: Report | None = None  # computed for the feedback stage
        self.feedback_line: str | None = None
        self._enter_stage(self.stage)

    # ---- public API --------------------------------------------------------------
    @property
    def state(self) -> State:
        return self._state

    @state.setter
    def state(self, new: State) -> None:
        if new != self._state:
            log.info("state %s→%s", self._state, new)
            old_stage = self.stage
            self._state = new
            if self.stage != old_stage:
                log.info("stage %s→%s", old_stage, self.stage)
                self._enter_stage(self.stage)
        self._state = new

    @property
    def stage(self) -> str | None:
        """intro | questions | feedback (client `stage` event); None after the end."""
        if self._state in (State.GREETING, State.INTRO):
            return "intro" if self.has_intro else "questions"
        if self._state == State.SESSION:
            return "questions"
        if self._state in (State.ANALYZING, State.FEEDBACK):
            return "feedback" if self.staged else None
        return None

    def _enter_stage(self, stage: str | None) -> None:
        if stage and stage not in self.stage_times:
            self.stage_times[stage] = int((time.perf_counter() - self._t0) * 1000)
            self.timings.stages = dict(self.stage_times)

    def set_candidate_name(self, name: str | None, *, is_first_name: bool = False) -> None:
        """The name from the account (or the dev room's name field), never from a transcript.
        Accepted only before the interview starts. `is_first_name`: the account's first name
        (AMI-36), used whole ("Mary Ann"); otherwise the first word of a full name."""
        if self._state != State.GREETING:
            log.warning("candidate name ignored: the interview has started")
            return
        if is_first_name and name:
            first: str | None = re.sub(r"[^\w '\-]", " ", name, flags=re.UNICODE)
            first = " ".join((first or "").split())[:60] or None
        else:
            first = first_name(name)
        if first:
            self.profile = self.profile.model_copy(update={"name": first, "name_source": "account"})
            log.info("candidate name from the account: %r", first)

    @property
    def candidate_name(self) -> str | None:
        return self.profile.name

    def _name_allowed(self) -> bool:
        """docs/interview-stages.md: at most one of every three lines."""
        if not self.profile.name:
            return False
        return self._lines_since_name >= max(1, get_settings().NAME_EVERY_N_LINES - 1)

    def _note_spoken(self, line: str) -> None:
        """A line was committed (is being spoken): advance the name spacing."""
        if line.strip():
            self._last_line = line
        name = self.profile.name
        if name and re.search(rf"\b{re.escape(name)}\b", line, re.IGNORECASE):
            self._lines_since_name = 0
        else:
            self._lines_since_name += 1

    def _strip_name(self, line: str) -> str:
        """Remove the name from a line where it is not allowed (follow-ups, spacing)."""
        name = self.profile.name
        if not name or not re.search(rf"\b{re.escape(name)}\b", line, re.IGNORECASE):
            return line
        out = re.sub(rf"(,\s*)?\b{re.escape(name)}\b(\s*,)?", "", line, flags=re.IGNORECASE)
        out = re.sub(r"\s{2,}", " ", out).strip(" ,")
        out = out[:1].upper() + out[1:] if out else out
        log.info("name removed from a line where it is not allowed: %r → %r", line, out)
        return out

    def profile_lines(self) -> list[str]:
        return self.profile.lines()

    def _check_note_lines(self) -> list[str]:
        """check-v3: every note so far as "- Q{n} ({question_id}): note"."""
        return [f"- Q{q.position} ({q.question.id}): {n}" for q in self.questions for n in q.notes]

    def _flow_note_lines(self, current: _QState | None) -> list[str]:
        """flow-v4: one note per earlier question (the current one is the latest answer)."""
        out: list[str] = []
        for q in self.questions:
            if q is current or not q.notes:
                continue
            out.append(f"- Q{q.position} ({q.question.id}): " + " ".join(q.notes))
        return out

    @property
    def current(self) -> _QState | None:
        return self.questions[-1] if self.questions and self.state == State.SESSION else None

    @property
    def progress(self) -> tuple[int, int]:
        return (len(self.questions), len(self.bank.questions))

    @property
    def has_pending_decision(self) -> bool:
        return self._uncommitted is not None

    def commit_pending(self) -> None:
        """The pending line started being spoken: apply its decision to the question state."""
        p = self._uncommitted
        if p is None:
            return
        self._uncommitted = None
        if isinstance(p, _PendingIntro):
            self._commit_intro(p)
            log.info("commit intro action=%s (line being spoken)", p.action)
            return
        self._commit(p)
        pos, total = self.progress
        log.info(
            "commit q=%s action=%s (line being spoken); now q=%d/%d",
            p.q.question.id,
            p.action,
            pos,
            total,
        )

    def discard_pending(self, why: str) -> None:
        """Drop the pending decision as if it never happened (re-judge, or the session ended)."""
        p = self._uncommitted
        if p is None:
            return
        self._uncommitted = None
        p.decision.discarded = True
        log.info(
            "discard pending decision q=%s action=%s say=%r: %s",
            "intro" if isinstance(p, _PendingIntro) else p.q.question.id,
            p.action,
            p.line.say,
            why,
        )

    def record_asked_text(self, text: str) -> None:
        """Called with Live's output transcript after each line: the record shows what was heard.

        AMI-28: a turn that is only an acknowledgement ("Thanks.", "Okay.") is not the question
        and does not consume the pending slot, and question 1 drops the greeting it was spoken
        with, so "Questions asked so far" lists questions and follow-ups only.
        """
        q = self.questions[-1] if self.questions else None
        spoken = text.strip()
        if q is None or not spoken or self._pending is None or self.state == State.INTRO:
            return
        if is_bare_ack(spoken):
            log.debug("asked text %r is an acknowledgement; still waiting for the line", spoken)
            return
        if self._pending == "question":
            if q.position == 1 and not self.has_intro:
                spoken = strip_greeting(spoken, q.question.text)
            q.asked_text = spoken
        elif self._pending == "followup" and q.followups:
            q.followups[-1] = spoken
        self._pending = None

    async def next_line(
        self,
        answer_pcm: bytes,
        *,
        nudge: bool = False,
        transcript_words: int | None = None,
        timing: AnswerTiming | None = None,
    ) -> NextLine:
        pos, total = self.progress
        if nudge:
            log.info("q=%d/%d nudge → %r", pos, total, NUDGE_LINE)
            return NextLine(NUDGE_LINE, kind="nudge")
        if self.state == State.GREETING:
            return self._greeting()
        if self.state == State.INTRO:
            return await self._intro_turn(answer_pcm, transcript_words, timing)
        if self.staged and self.state in (State.ANALYZING, State.FEEDBACK):
            return self._feedback_turn()
        if self.state != State.SESSION:
            log.warning("next_line called in state %s; ending", self.state)
            return NextLine("", end=True, kind="empty")
        if self._uncommitted is not None:
            # The loop re-judges by discarding first; anything else is a stale pending line.
            self.discard_pending("superseded by a new next_line")
        if transcript_words == 0 or not answer_pcm:
            log.info(
                "q=%d/%d no words (audio=%.1fs); staying silent",
                pos,
                total,
                len(answer_pcm) / PCM_BYTES_PER_SECOND,
            )
            return NextLine("", kind="empty")  # cough or noise: stay silent, buffer grows
        q = self.questions[-1]
        chunks = (timing or q.timing).chunks
        transcript = " ".join(c.text.strip() for c in chunks if c.text.strip()) or None
        transcript, echo = detect_echo(transcript, self._last_line)
        if echo == "full":
            return self._echo_only(f"q={pos}/{total}")
        if echo is not None:
            self.timings.echo_transcripts += 1
            log.warning(
                "transcript echoes the interviewer's line (leading echo stripped): %r",
                self._last_line,
            )
        pending = await self._decide(q, answer_pcm, transcript_words, transcript, timing)
        if self.defer_commit and pending.line.say:
            self._uncommitted = pending
            log.info(
                "pending q=%s action=%s until its line is spoken", q.question.id, pending.action
            )
        else:
            self._commit(pending)
        return pending.line

    async def finish(self, interview_id: str) -> Report:
        """Await grading, compute scores in code, run the final analysis. Safe from any state.
        After the feedback stage the report it computed is returned as is."""
        if self.report_ready is not None:
            if self.state in (State.ANALYZING, State.FEEDBACK):
                self.state = State.COMPLETE
            return self.report_ready
        return await self._compute_report(interview_id, spoken=False)

    async def prepare_feedback(self, interview_id: str) -> str:
        """Feedback stage (docs/interview-stages.md §4.5): grading + the final analysis with
        the spoken summary; the backend prefixes the overall score. Never raises."""
        try:
            report = await self._compute_report(interview_id, spoken=True)
        except Exception:  # noqa: BLE001  the interview must still end with a line
            log.exception("feedback stage: report failed")
            self.feedback_line = FEEDBACK_FALLBACK
            return self.feedback_line
        self.report_ready = report
        spoken = (report.analysis.spoken_feedback or "").strip()
        if not spoken:
            self.feedback_line = FEEDBACK_FALLBACK
        elif report.overall_score is not None:
            score = f"Your overall score is {report.overall_score:.1f} out of 5."
            self.feedback_line = f"{score} {spoken}"
        else:
            self.feedback_line = spoken
        log.info("feedback ready: %r", self.feedback_line)
        return self.feedback_line

    def _transcripts(self) -> list[str]:
        """AMI-43: everything the candidate said, for checking the analysis's quotes: the
        graders' verbatim transcripts and Live's transcripts."""
        out: list[str] = []
        for q in self.questions:
            if q.result is not None and q.result.result is not None:
                out.append(q.result.result.transcript)
            out.extend(q.said)
        return [t for t in out if t]

    def _no_answer_context(self) -> dict[str, dict[str, str]]:
        """BUGS.md #9: for questions closed without a usable answer, what the candidate said
        (Live's transcript) and Check's reason, so the analysis can tell a non-answer from
        silence."""
        out: dict[str, dict[str, str]] = {}
        for q in self.questions:
            if q.result is None or q.result.status != "no_answer":
                continue
            said = " ".join(q.said).strip()
            out[q.question.id] = {
                "answer_status": "not_addressed" if said else "silent",
                "candidate_said": said[:1500],
                "decision_reason": q.close_reason,
            }
        return out

    def _echo_only(self, where: str) -> NextLine:
        """BUGS.md #14 (session 3d1ffa84): the turn's whole transcript is the interviewer's own
        line coming back (speakers, no headphones). It is not an answer: no Check, Flow or intro
        check, nothing moves on. The InterviewLoop drops the echo and delivers the line again
        if it was cut off, else keeps listening."""
        self.timings.echo_transcripts += 1
        self.timings.echo_only_turns += 1
        log.warning(
            "transcript echoes the interviewer's line (whole transcript): not an answer, %s "
            "stays open (no Check or Flow): %r",
            where,
            self._last_line,
        )
        return NextLine("", kind="echo")

    def _feedback_turn(self) -> NextLine:
        """next_line during ANALYZING/FEEDBACK: the spoken feedback once it is ready."""
        if self.state == State.ANALYZING and self.feedback_line is not None:
            self.state = State.FEEDBACK
            return NextLine(self.feedback_line, end=True, kind="feedback")
        log.info("next_line while %s: nothing to say yet", self.state)
        return NextLine("", kind="empty")

    async def retry_analysis(self, interview_id: str) -> Report:
        """BUGS.md #15: the final analysis failed in the call, so the spoken feedback fell back.
        One more attempt after the call with ANALYSIS_RETRY_TIMEOUT_S, so the stored report is
        complete; if that fails too, the report keeps the fallback text."""
        st = get_settings()
        log.warning(
            "analysis failed in the call: retrying once after the call (timeout %.0fs)",
            st.ANALYSIS_RETRY_TIMEOUT_S,
        )
        report = await self._compute_report(
            interview_id,
            spoken=self._report_spoken,
            timeout_s=st.ANALYSIS_RETRY_TIMEOUT_S,
            retries=0,
            retry=True,
        )
        if self.report_ready is not None:
            self.report_ready = report
        if self.analysis_failed:
            log.error("analysis retry after the call failed: the report keeps the fallback text")
        else:
            log.info("analysis retry after the call ok: the report is complete")
        return report

    async def _compute_report(
        self,
        interview_id: str,
        *,
        spoken: bool,
        timeout_s: float | None = None,
        retries: int = ANALYSIS_RETRIES,
        retry: bool = False,
    ) -> Report:
        t0 = time.perf_counter()
        self._report_spoken = spoken
        self.discard_pending("session ended before the line was spoken")
        for q in self.questions:
            self._cancel_spec_flow(q)
        if self.state in (State.GREETING, State.SESSION):
            self.state = State.ABORTED
        # close an open question with whatever it has
        if self.questions and self.questions[-1].result is None and self.questions[-1].task is None:
            self._close(self.questions[-1])
        tasks = [q.task for q in self.questions if q.task]
        await asyncio.gather(*tasks, return_exceptions=True)
        results = [q.result for q in self.questions if q.result is not None]
        criteria_avg = scoring.criterion_averages(results, self.rubric)
        overall = scoring.overall_score(criteria_avg, self.weights)
        ungraded = sum(r.status == "ungraded" for r in results)
        log.info(
            "scores criteria=%s overall=%s (questions=%d ungraded=%d)",
            criteria_avg,
            overall,
            len(results),
            ungraded,
        )
        previous_improvements = prompt_previous_improvements(
            self.previous_attempts, self.other_sessions
        )
        earlier = prompt_earlier_sessions(self.earlier_sessions, self.interview_id)
        areas = open_areas(self.earlier_sessions)
        prompt_tokens: int | None = None
        a0 = time.perf_counter()
        try:
            analysis, t = await run_analyze_timed(
                results,
                criteria_avg,
                overall,
                spoken=spoken,
                candidate_name=self.profile.name,
                profile=self.profile.model_dump(exclude={"name", "name_source"}),
                answer_context=self._no_answer_context(),
                persona=self.bank.persona,
                previous_attempts=prompt_attempts(self.previous_attempts),
                criteria_names={c.id: c.name for c in self.rubric.criteria},
                transcripts=self._transcripts(),
                other_sessions=prompt_other_sessions(self.other_sessions),
                previous_improvements=previous_improvements,
                session_id=interview_id,
                earlier_sessions=earlier,  # type: ignore[arg-type]
                open_areas=areas,  # type: ignore[arg-type]
                timeout_s=timeout_s,
                retries=retries,
            )
            prompt_tokens = t.prompt_tokens
            self.analysis_failed = False
            if retry:
                self.timings.analysis_retry = {"ok": True, "ms": t.ms}
            else:
                self.analysis_ms = t.ms
                self.timings.analysis_ms = t.ms
        except LMError as e:
            log.error(
                "final analysis failed%s after %dms: %s",
                " (retry after the call)" if retry else "",
                int((time.perf_counter() - a0) * 1000),
                e,
            )
            self.analysis_failed = True
            if retry:
                self.timings.analysis_retry = {"ok": False, "ms": None}
            else:
                self.timings.analysis_failed = True
            analysis = AnalysisOutput(
                summary="Written feedback is unavailable because of a system error."
            )
        sessions = len(earlier) if self.earlier_sessions else len(self.previous_attempts)
        self.timings.analysis_input = {
            "earlier_sessions": len(earlier),
            "open_areas": len(areas),
            "previous_attempts": len(self.previous_attempts),
            "prompt_tokens": prompt_tokens,
        }
        if self.state == State.ANALYZING and not spoken:
            self.state = State.COMPLETE
        self.timings.questions = self.question_rows()
        log.info(
            "finish awaited=%d ungraded=%d overall=%s analysis=%sms sessions=%d open_areas=%d "
            "prompt_tokens=%s%s total=%dms",
            len(tasks),
            ungraded,
            overall,
            (self.timings.analysis_retry or {}).get("ms") if retry else self.analysis_ms,
            sessions,
            len(areas),
            prompt_tokens,
            " (retry after the call)" if retry else "",
            int((time.perf_counter() - t0) * 1000),
        )
        version = get_settings().ANALYZE_PROMPT.lower() if spoken else "v1"
        v3 = version in ("v3", "v4", "v5", "v6")  # summary and progress (AMI-41) from v3 on
        deltas = compute_deltas(overall, criteria_avg, self.previous_attempts)
        has_history = bool(
            self.previous_attempts
            or (version == "v5" and self.other_sessions)
            or (version == "v6" and self.earlier_sessions)
        )
        progress = analysis.progress.model_dump() if v3 and has_history else None
        continued = [i.continues for i in analysis.improvements if i.continues]
        same_n = sum(e["same_interview"] for e in earlier)
        log.info(
            "history version=%s same_interview=%d other_interviews=%d previous_improvements=%d "
            "open_areas=%d continued=%d %s",
            version,
            same_n if version == "v6" else len(self.previous_attempts[-3:]),
            len(earlier) - same_n if version == "v6" else len(self.other_sessions),
            sum(len(e["improvements"]) for e in earlier)
            if version == "v6"
            else len(previous_improvements),
            len(areas) if version == "v6" else 0,
            len(continued),
            continued,
        )
        log.info(
            "progress previous_attempts=%d deltas_overall=%s progress=%s summary_words=%d",
            len(self.previous_attempts),
            deltas["overall"],
            "yes" if progress else "no",
            len(analysis.interview_summary.split()),
        )
        return Report(
            interview_id=interview_id,
            overall_score=overall,
            criteria=criteria_avg,
            questions=results,
            analysis=analysis,
            prompt_version=VERSIONS[
                {
                    "v6": "analyze_v6",
                    "v5": "analyze_v5",
                    "v4": "analyze_v4",
                    "v3": "analyze_v3",
                }.get(version, "analyze")
            ],
            interview_summary=(analysis.interview_summary or None) if v3 else None,
            progress=progress,
            deltas=deltas,
            delivery_summary=delivery_summary(results),  # AMI-43, computed in code
        )

    async def abandon(self, status: str) -> None:
        """Non-COMPLETE ending (CANCELLED | ABORTED | FAILED): save what was graded, no analysis.

        Grading tasks already running get up to GRADE_TIMEOUT_S to land (each calls
        on_question_graded when it does); the rest are cancelled.
        """
        new = State(status)
        assert new in (State.CANCELLED, State.ABORTED, State.FAILED)
        self.discard_pending(f"session ended ({status}) before the line was spoken")
        self.state = new
        for q in self.questions:
            self._cancel_spec_flow(q)
        running = [q.task for q in self.questions if q.task and not q.task.done()]
        log.info("abandon status=%s grading_running=%d", status, len(running))
        if running:
            _done, pending = await asyncio.wait(running, timeout=get_settings().GRADE_TIMEOUT_S)
            for t in pending:
                log.warning("abandon: cancelling unfinished grading task")
                t.cancel()
        self.timings.questions = self.question_rows()

    def question_rows(self) -> list[dict[str, Any]]:
        return [
            {
                "question_id": q.question.id,
                "decisions": len(q.check_ms),
                "follow_ups": len(q.followups),
                "clarifies": q.clarifies,
                "score": q.result.score if q.result else None,
                "status": q.result.status if q.result else None,
            }
            for q in self.questions
        ]

    # ---- internals ---------------------------------------------------------------
    def _greeting(self) -> NextLine:
        intro = self.bank.intro
        name = self.profile.name
        if intro is not None:
            # AMI-30: the opening (with the account name) and the intro question.
            self.state = State.INTRO
            opening = render_template(
                intro.opening, name=name, question_count=len(self.bank.questions)
            )
            line = f"{opening} {intro.question}"
            self._intro_asked = [intro.question]
            self._note_spoken(line)
            log.info("intro greeting → %r", line)
            return NextLine(line, kind="greeting")
        self.state = State.SESSION
        self._open(self.bank.questions[0])
        greeting = render_template(
            self.bank.greeting, name=name, question_count=len(self.bank.questions)
        )
        # AMI-38: a stored opening already ends with question 1, exactly as written.
        line = (
            greeting
            if self.bank.greeting_has_question
            else f"{greeting} {self.bank.questions[0].text}"
        )
        self._note_spoken(line)
        # AMI-37/40: a session built from an interview opens with its introduction ("opening";
        # the room shows the Introduction chip until question 1 is answered).
        kind = "opening" if self.staged and not self.has_intro else "greeting"
        log.info("q=1/%d %s → %r", len(self.bank.questions), kind, line)
        return NextLine(line, kind=kind)

    async def _intro_turn(
        self, answer_pcm: bytes, words: int | None, timing: AnswerTiming | None
    ) -> NextLine:
        """INTRO (docs/interview-stages.md §1, §4.2): the intro check updates the profile and
        asks up to `max_followups` short questions; then Flow writes the line into question 1
        with the intro answers as the latest answer. Nothing is graded."""
        intro = self.bank.intro
        assert intro is not None
        if words == 0 or not answer_pcm:
            log.info("intro: no words; staying silent")
            return NextLine("", kind="empty")
        chunks = timing.chunks if timing else []
        transcript_raw: str | None = " ".join(c.text.strip() for c in chunks if c.text.strip())
        transcript_raw, echo = detect_echo(transcript_raw, self._last_line)
        if echo == "full":
            return self._echo_only("the intro")
        if echo is not None:
            self.timings.echo_transcripts += 1
            log.warning(
                "transcript echoes the interviewer's line (leading echo stripped): %r",
                self._last_line,
            )
        transcript = transcript_raw or ""
        asked = self._intro_asked[-1] if self._intro_asked else intro.question
        left = max(0, intro.max_followups - self._intro_followups)
        t0 = time.perf_counter()
        check_ms: int | None = None
        try:
            out, it = await run_intro_check(
                self.bank.title,
                self.profile.name,
                self.profile.lines(),
                asked,
                left,
                transcript,
            )
            check_ms = it.ms
            merged = self.profile.merged(out.profile.as_profile())
            action, say, reason = out.action, out.say.strip(), out.reason
        except LMError as e:
            log.error("intro check failed → start the questions: %s", e)
            merged, action, say, reason = self.profile, "done", "", "intro check failed"
        if action == "ask" and (left <= 0 or not say):
            action = "done"
        log.debug("profile %s", merged.model_dump(exclude_none=True))
        flow_ms: int | None = None
        anchored: bool | None = None
        anchor: list[str] = []
        if action == "ask":
            line = NextLine(say if self._name_allowed() else self._strip_name(say), kind="intro")
            flow_input = None
        else:
            q1 = self.bank.questions[0]
            latest = " ".join([*self._intro_said, transcript]).strip()
            name = merged.name if self._name_allowed() else None
            say1, flow_ms, flow_input = await self._flow_line(
                current_asked=asked,
                latest_answer=latest,
                next_q=q1,
                asked_so_far=list(self._intro_asked),
                profile_lines=merged.lines(),
                note_lines=[],
                name=name,
                deadline_s=get_settings().DECISION_DEADLINE_S - (time.perf_counter() - t0),
            )
            if name is None and merged.name:
                say1 = re.sub(
                    rf"(,\s*)?\b{re.escape(merged.name)}\b(\s*,)?", "", say1, flags=re.IGNORECASE
                ).strip(" ,")
            line = NextLine(say1, kind="question")
            context = " ".join([*merged.lines(), latest])
            anchor = anchor_overlap(say1, context, q1.text)
            anchored = bool(anchor) if flow_input in ("text", "speculative") else False
        decision = Decision(
            question_id="intro",
            action=action,
            parallel_ms=int((time.perf_counter() - t0) * 1000),
            check_ms=check_ms,
            flow_ms=flow_ms,
            audio_s=round(len(answer_pcm) / PCM_BYTES_PER_SECOND, 1),
            words=words,
            check_failed=check_ms is None,
            check_input="text",
            flow_input=flow_input,
            stage="intro",
            anchored=anchored,
            anchor_words=anchor,
            line=line.say,
        )
        self.timings.decisions.append(decision)
        log.info(
            "intro words=%s action=%s check=%sms flow=%sms reason=%r profile_fields=%s "
            "anchored=%s %s say=%r",
            words,
            action,
            check_ms,
            flow_ms,
            reason,
            merged.filled_fields(),
            anchored,
            anchor,
            line.say,
        )
        pending = _PendingIntro(merged, action, asked, transcript, line, decision)
        if self.defer_commit:
            self._uncommitted = pending
        else:
            self._commit_intro(pending)
        return line

    def _commit_intro(self, p: _PendingIntro) -> None:
        self.profile = p.profile
        self.timings.profile_fields = self.profile.filled_fields()
        if p.transcript:
            self._intro_said.append(p.transcript)
        self._note_spoken(p.line.say)
        log.debug("profile committed %s", self.profile.model_dump(exclude_none=True))
        if p.action == "ask":
            self._intro_followups += 1
            self._intro_asked.append(p.line.say)
            return
        self.state = State.SESSION
        self._open(self.bank.questions[0])

    async def _flow_line(
        self,
        *,
        current_asked: str,
        latest_answer: str,
        next_q: Question,
        asked_so_far: list[str],
        profile_lines: list[str],
        note_lines: list[str],
        name: str | None,
        deadline_s: float,
    ) -> tuple[str, int | None, str]:
        """One Flow call with a deadline; the bank's raw question on failure or timeout."""
        try:
            async with asyncio.timeout(max(0.5, deadline_s)):
                out, ft, used = await run_flow_input(
                    self.bank.title,
                    asked_so_far,
                    [],
                    current_asked,
                    b"",
                    next_q.text,
                    latest_answer,
                    input_mode="text",
                    name=name,
                    profile_lines=profile_lines,
                    note_lines=note_lines,
                    latest_answer=latest_answer,
                    persona=self.bank.persona,
                    next_question_tags=next_q.tags,
                )
        except (TimeoutError, LMError) as e:
            log.warning("flow into %s failed (%s): raw question", next_q.id, type(e).__name__)
            return f"{RAW_LEAD_IN}{next_q.text}", None, "raw-fallback"
        if not out.say.strip():
            return f"{RAW_LEAD_IN}{next_q.text}", ft.ms, "raw-fallback"
        line, note = enforce_ack_limit(out.say, max_words=self._ack_max_words())
        if note == "trimmed":
            log.info("flow acknowledgement trimmed: %r", line)
        return self._name_first(line, name), ft.ms, used

    @staticmethod
    def _ack_max_words() -> int:
        v = get_settings().FLOW_PROMPT.lower()
        return FLOW_V4_ACK_MAX_WORDS if v in ("v4", "v4.1", "v5") else ACK_MAX_WORDS

    def _open(self, question: Question) -> None:
        self.questions.append(_QState(len(self.questions) + 1, question, question.text))
        self._pending = "question"
        log.info("open q=%d/%d id=%s", len(self.questions), len(self.bank.questions), question.id)
        self._start_spec_flow(self.questions[-1])

    def _start_spec_flow(self, q: _QState) -> None:
        """Precompute the transition into the next question while the candidate answers."""
        self._cancel_spec_flow(q)
        nxt = self._next_question()
        settings = get_settings()
        if nxt is None or not settings.SPECULATIVE_FLOW:
            return
        if settings.FLOW_MODE.lower() != "speculative":
            return  # fresh mode: Flow runs on every answer; no second (speculative) request
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return
        q.spec_flow = asyncio.create_task(
            run_flow_input(
                self.bank.title,
                self._asked_so_far(),
                self._earlier_transcripts(),
                q.asked_text,
                b"",
                nxt.text,
                None,
                speculative=True,
                persona=self.bank.persona,
                next_question_tags=nxt.tags,
            ),
            name=f"spec-flow-{q.question.id}",
        )
        log.debug("speculative flow started q=%s", q.question.id)

    @staticmethod
    def _cancel_spec_flow(q: _QState) -> None:
        if q.spec_flow is not None and not q.spec_flow.done():
            q.spec_flow.cancel()
        q.spec_flow = None

    def _next_question(self) -> Question | None:
        i = len(self.questions)
        return self.bank.questions[i] if i < len(self.bank.questions) else None

    async def _decide(
        self,
        q: _QState,
        answer_pcm: bytes,
        words: int | None,
        transcript: str | None = None,
        timing: AnswerTiming | None = None,
    ) -> _PendingDecision:
        """Run Check ∥ Flow and choose the line. Changes nothing in the question state: the
        returned decision is applied by `_commit` (at once, or when its line is spoken).

        AMI-28: with FLOW_MODE=fresh, Flow runs on this answer's transcript in parallel with
        Check (the document's design), so the transition can build on what was just said. Its
        line is spoken only on move_on, so the Brain waits for Flow only then; a follow-up or
        clarification is decided as soon as Check answers. If the fresh Flow misses the
        decision deadline or fails, the speculative line (if ready) and then the bank's raw
        question are the fallbacks.
        """
        pos, total = self.progress
        nxt = self._next_question()
        settings = get_settings()
        deadline = settings.DECISION_DEADLINE_S
        fresh_mode = settings.FLOW_MODE.lower() != "speculative"
        t0 = time.perf_counter()
        check_t = asyncio.create_task(
            run_check_input(
                q.question,
                q.asked_text,
                q.followups,
                answer_pcm,
                transcript,
                profile_lines=self.profile.lines(),
                note_lines=self._check_note_lines(),
                persona=self.bank.persona,
            )
        )
        latest_answer = " ".join([*q.said, transcript or ""]).strip() or None
        flow_name = self.profile.name if self._name_allowed() else None
        spec_t = q.spec_flow if q.spec_flow is not None and not q.spec_flow.cancelled() else None
        flow_t: asyncio.Task[tuple[FlowOutput, LMTiming, str]] | None
        fresh = False
        if nxt is None:
            flow_t = None
            spec_t = None
            self._cancel_spec_flow(q)
        elif spec_t is not None and not fresh_mode:
            # AMI-25: the precomputed line. Not consumed here: a discarded decision leaves it
            # for the re-judge; committing a move_on cancels it, a follow-up restarts it.
            flow_t = spec_t
        else:
            flow_t = asyncio.create_task(
                run_flow_input(
                    self.bank.title,
                    self._asked_so_far(),
                    self._earlier_transcripts(),
                    q.asked_text,
                    answer_pcm,
                    nxt.text,
                    transcript,
                    name=flow_name,
                    profile_lines=self.profile.lines(),
                    note_lines=self._flow_note_lines(q),
                    latest_answer=latest_answer,
                    persona=self.bank.persona,
                    next_question_tags=nxt.tags,
                ),
                name=f"flow-{q.question.id}",
            )
            fresh = True
        deadline_hit = False
        done, _ = await asyncio.wait({check_t}, timeout=deadline)
        if check_t not in done:
            # The decision needs Check; wait for it (its own timeout/retries bound this).
            deadline_hit = True
            log.warning(
                "decision deadline %.0fs hit: Check still pending, waiting for it", deadline
            )
            await asyncio.wait({check_t})

        check_ms = flow_ms = -1
        check_input: str | None = None
        flow_input: str | None = None
        check_r: Any = check_t.exception() or check_t.result()
        ct: LMTiming | None = None
        ft: LMTiming | None = None
        if isinstance(check_r, tuple):
            check, ct, check_input = check_r
            check_ms = ct.ms
        else:
            log.error("check failed → move_on fallback (answer kept): %r", check_r)
            check = CheckOutput(reason="check failed", relevant=True, action="move_on", say="")
        action = check.action
        say = check.say.strip()
        # decision-table guards
        reason = ""
        if action in ("follow_up", "clarify") and not say:
            action, reason = "move_on", "empty say"
        if action == "follow_up" and q.followups:
            action, reason = "move_on", "follow-up already used"  # one follow-up per question
        if action == "clarify" and q.clarifies >= MAX_CLARIFY:
            action, reason = "move_on", "clarify cap"  # after two clarifications, move on

        flow_timed_out = False
        if flow_t is not None and not flow_t.done():
            if action == "move_on":
                left = deadline - (time.perf_counter() - t0)
                await asyncio.wait({flow_t}, timeout=max(0.0, left))
                if not flow_t.done():
                    deadline_hit = flow_timed_out = True
                    log.warning("decision deadline hit: flow pending, using a fallback line")
                    flow_t.cancel()
                    with contextlib.suppress(BaseException):
                        await flow_t
            elif fresh:
                # Follow-up or clarify: Flow's line is not spoken, so do not wait for it. It
                # finishes in the background (the document keeps it running) and is dropped.
                flow_t.add_done_callback(_drop_task_result)
        parallel_ms = int((time.perf_counter() - t0) * 1000)

        flow: FlowOutput | None = None
        flow_failed = False
        if flow_t is not None and flow_t.done() and not flow_t.cancelled():
            flow_r: Any = flow_t.exception() or flow_t.result()
            if isinstance(flow_r, tuple):
                flow, ft, flow_input = flow_r
                flow_ms = ft.ms
                if flow_input == "speculative":
                    flow_input = "precomputed"
            else:
                flow_failed = True
                log.error("flow failed → fallback line: %r", flow_r)
        if action == "move_on" and nxt is not None and (flow is None or not flow.say.strip()):
            spec_line = _ready_line(spec_t) if fresh else None
            if spec_line is not None:
                flow, flow_input = spec_line, "speculative-fallback"
            else:
                flow, flow_input = None, "raw-fallback"
            log.info("flow line unavailable: using %s", flow_input)
        if action == "follow_up":
            say = self._strip_name(say)  # a follow-up probes a gap: never with the name
        elif not self._name_allowed():
            say = self._strip_name(say)
        if flow is not None and flow_name is None:
            flow = FlowOutput(say=self._strip_name(flow.say))
        line = self._line_for(nxt, action, say, flow)
        anchored: bool | None = None
        anchor: list[str] = []
        if action == "move_on" and nxt is not None:
            context = " ".join(
                [*self.profile.lines(), *self._flow_note_lines(q), latest_answer or ""]
            )
            anchor = anchor_overlap(line.say, context, nxt.text)
            anchored = bool(anchor) if flow_input in ("text", "audio", "precomputed") else False
        decision = Decision(
            question_id=q.question.id,
            action=action,
            parallel_ms=parallel_ms,
            check_ms=check_ms if check_ms >= 0 else None,
            flow_ms=flow_ms if (nxt is not None and flow_ms >= 0) else None,
            audio_s=round(len(answer_pcm) / PCM_BYTES_PER_SECOND, 1),
            words=words,
            check_failed=not isinstance(check_r, tuple),
            flow_failed=flow_failed,
            flow_timed_out=flow_timed_out,
            deadline_hit=deadline_hit,
            check_input=check_input,
            flow_input=flow_input,
            check_prompt_tokens=ct.prompt_tokens if ct else None,
            check_thought_tokens=ct.thought_tokens if ct else None,
            flow_thought_tokens=ft.thought_tokens if ft else None,
            anchored=anchored,
            anchor_words=anchor,
            line=line.say,
        )
        # Every decision's wait was real, so it is recorded even if it is later discarded.
        self.timings.decisions.append(decision)
        log.info(
            "q=%d/%d words=%s audio=%.1fs input=check:%s/flow:%s action=%s%s relevant=%s "
            "check=%dms flow=%dms parallel=%dms%s thought=check:%s/flow:%s reason=%r "
            "note=%r anchored=%s %s say=%r",
            pos,
            total,
            words,
            len(answer_pcm) / PCM_BYTES_PER_SECOND,
            check_input or "-",
            flow_input or "-",
            action,
            f" (was {check.action}: {reason})" if reason else "",
            check.relevant,
            check_ms,
            flow_ms,
            parallel_ms,
            " deadline_hit" if deadline_hit else "",
            "-" if ct is None or ct.thought_tokens is None else ct.thought_tokens,
            "-" if ft is None or ft.thought_tokens is None else ft.thought_tokens,
            check.reason,
            check.note,
            anchored,
            anchor,
            line.say,
        )
        return _PendingDecision(
            q=q,
            nxt=nxt,
            action=action,
            say=say,
            answer_pcm=answer_pcm,
            relevant=check.relevant,
            check_ms=check_ms,
            flow_ms=flow_ms,
            timing=timing,
            line=line,
            decision=decision,
            transcript=transcript,
            note=check.note.strip(),
            reason=check.reason.strip(),
        )

    def _line_for(
        self, nxt: Question | None, action: str, say: str, flow: FlowOutput | None
    ) -> NextLine:
        """The line a decision speaks. Pure: the question state is changed only by `_commit`."""
        if action == "follow_up":
            return NextLine(say, kind="follow_up")
        if action == "clarify":
            return NextLine(say, kind="clarify")
        if nxt is None:
            closing_name = self.profile.name if self._name_allowed() else None
            closing = render_template(self.bank.closing, name=closing_name)
            # Staged banks continue into the spoken feedback after the closing line.
            return NextLine(closing, end=not self.staged, kind="closing")
        if flow and flow.say.strip():
            line, note = enforce_ack_limit(flow.say, max_words=self._ack_max_words())
            if note == "trimmed":
                log.info(
                    "flow acknowledgement over %d words trimmed: %r", self._ack_max_words(), line
                )
            elif note == "fused":
                log.warning(
                    "flow acknowledgement over %d words is part of the question sentence; kept "
                    "as is: %r",
                    self._ack_max_words(),
                    line,
                )
            line = self._name_first(line, first_name(self.profile.name))
        else:
            line = f"{RAW_LEAD_IN}{nxt.text}"
        return NextLine(line)

    @staticmethod
    def _name_first(line: str, name: str | None) -> str:
        """flow-v4.1: the name never follows an acknowledgement ("Got it. Hussain, ...")."""
        if get_settings().FLOW_PROMPT.lower() not in ("v4.1", "v5"):
            return line
        out, moved = name_first(line, name)
        if moved:
            log.info("flow: acknowledgement before the name dropped: %r", out)
        return out

    def _commit(self, p: _PendingDecision) -> None:
        """Apply a decision: the answer's timing and clip, then the decision table's action."""
        q = p.q
        if p.timing is not None:
            q.timing = p.timing
        q.timing.answer_seconds += len(p.answer_pcm) / PCM_BYTES_PER_SECOND
        q.check_ms.append(p.check_ms)
        if p.nxt is not None:
            q.flow_ms.append(p.flow_ms)
        if p.transcript and p.transcript.strip():
            q.said.append(p.transcript.strip())
        if p.note:
            q.notes.append(p.note)
            log.debug("note q=%s: %s", q.question.id, p.note)
        self._note_spoken(p.line.say)
        if p.relevant:
            q.kept_clips.append(p.answer_pcm)
            if p.transcript and p.transcript.strip():
                q.answer_texts.append(p.transcript.strip())  # before Flow is restarted below
        if p.action == "follow_up":
            q.followups.append(p.say)
            q.timing.followups_needed += 1
            self._pending = "followup"
            self._start_spec_flow(q)  # inputs changed (a follow-up was asked): precompute again
            return
        if p.action == "clarify":
            q.clarifies += 1
            self._pending = "clarify"
            self._start_spec_flow(q)
            return
        # move_on: close, grade, advance
        q.close_reason = p.reason
        self._cancel_spec_flow(q)
        self._close(q)
        if p.nxt is None:
            self.state = State.ANALYZING
            self._pending = None
            return
        self._open(p.nxt)

    def _close(self, q: _QState) -> None:
        if q.result is not None or q.task is not None:
            return
        if not q.kept_clips:
            # "I don't know", skip, silence, off-topic: lowest score everywhere, still counted
            grade = lowest_grade(self.rubric)
            q.result = self._make_result(q, grade, "no_answer")
            log.info(
                "close q=%s kept_answers=0 status=no_answer score=%s", q.question.id, q.result.score
            )
            return
        log.info(
            "close q=%s kept_answers=%d followups=%d grading started",
            q.question.id,
            len(q.kept_clips),
            len(q.followups),
        )
        q.task = asyncio.create_task(self._grade(q))

    async def _grade(self, q: _QState) -> None:
        try:
            grade, t = await run_grade_timed(
                q.question, q.asked_text, q.followups, self.rubric, q.kept_clips
            )
            q.grade_ms = t.ms
            self.timings.grades.append((q.question.id, t.ms))
            q.result = self._make_result(q, grade, "graded")
            log.info(
                "graded q=%s score=%s %dms criteria=%s",
                q.question.id,
                q.result.score,
                t.ms,
                {c.id: c.score for c in grade.criteria},
            )
        except LMError as e:
            log.error("grading failed for %s; marking ungraded: %s", q.question.id, e)
            self.timings.grade_failures += 1
            q.result = self._make_result(q, None, "ungraded")
        finally:
            q.kept_clips.clear()  # audio is dropped after grading
        if self.on_question_graded:
            await self.on_question_graded(q.result)

    def _make_result(self, q: _QState, grade: GradeOutput | None, status: str) -> QuestionResult:
        return QuestionResult(
            position=q.position,
            question_id=q.question.id,
            asked_text=q.asked_text,
            followups=list(q.followups),
            result=grade,
            score=scoring.question_score(grade.criteria, self.weights) if grade else None,
            metrics=delivery_metrics(grade.transcript if grade else "", q.timing),
            status=status,  # type: ignore[arg-type]
            # AMI-38: a tagged question's grading prompt adds its categories (grade-v1.1)
            prompt_version=VERSIONS["grade_categories" if q.question.tags else "grade"],
        )

    def _asked_so_far(self) -> list[str]:
        out: list[str] = []
        for q in self.questions:
            out.append(q.asked_text)
            out.extend(q.followups)
        return out

    def _earlier_transcripts(self) -> list[tuple[int, str]]:
        """What the candidate has said so far, per question, for Flow's context.

        AMI-28: Live's transcripts of each question's committed answers are used at once
        (including the open question's earlier parts, e.g. the answer before a follow-up), so
        the context no longer lags behind grading; a finished grading transcript, which is more
        accurate, replaces them when it exists. The answer being judged right now is passed to
        Flow separately as the latest answer.
        """
        out: list[tuple[int, str]] = []
        for q in self.questions:
            graded = (
                q.result.result.transcript
                if q.result and q.result.result and q.result.status == "graded"
                else ""
            )
            text = graded.strip() or " ".join(q.answer_texts).strip()
            if text:
                out.append((q.position, text))
        return out

    def timing_rows(self) -> list[tuple[str, str, int]]:
        """(step, question_id, ms) rows for the CLI timing table."""
        return self.timings.rows()


__all__ = ["MAX_CLARIFY", "NUDGE_LINE", "Brain", "LMTiming", "NextLine", "State", "Timings"]


# ---- the server loop: one task owns every timer -----------------------------------------

CONNECT_TIMEOUT_S = 20


class BridgeLike(Protocol):
    connected: asyncio.Event

    async def send_text(self, text: str) -> None: ...
    async def send_tool_response(self, call_id: str, say: str, end: bool) -> None: ...
    async def close(self) -> None: ...


class InterviewLoop:
    """Waits on `call.inbox` with a timeout equal to the time left on the inactivity clock.

    Nothing else sleeps or schedules timers (overview, "Inactivity").
    """

    def __init__(
        self, call: Call, bridge: BridgeLike, brain: Any, *, hooks: Hooks | None = None
    ) -> None:
        self.call = call
        self.bridge = bridge
        self.brain = brain
        self.hooks: Hooks = hooks or NullHooks()
        self._words = 0
        self._chunks: list[TranscriptChunk] = []
        self._asked_at: float = 0.0
        self._ending = False
        self._speaking = False  # a tool response with a non-empty `say` is being spoken
        self._last_turn = 0
        self._last_spoke_s = 0.0
        self._playback_pending = False  # playback_done arrived before the spoken turn ended
        # AMI-29: an acknowledgement ("Thank you.") Live speaks while the Brain decides is not the
        # line. Only the turn that carries the line ends SAYING and starts the clock.
        self._line_started = False  # SpeechStarted seen for the pending line
        self._delivered_turn: int | None = None  # Live turn that last carried a line
        # The real LiveBridge marks acknowledgement turns and emits SpeechStarted; older or fake
        # bridges do not, and keep the previous rule (defer any early playback_done).
        self._bridge_reports_delivery = bool(getattr(bridge, "reports_delivery", False))
        # AMI-30 feedback stage: the clock is off from the closing line; the analysis runs in
        # the background and "[feedback ready]" goes to Live once the closing line has played.
        self._clock_off = False
        self._feedback_task: asyncio.Task[str] | None = None
        self._feedback_ready = False
        self._closing_played = False
        self._feedback_sent = False
        self._stage_sent: str | None = None
        self._rate: dict[str, int] = {}
        # BUGS.md #7: the report is saved as soon as the analysis is done; the interview then
        # completes even if the feedback is interrupted or never reported as played.
        self._report_saved = False
        self._complete_by: float | None = None
        # BUGS.md #8: re-prompts for a line Live did not speak.
        self._line_reprompts = 0
        self._force_redeliver = False
        self._words_at_send = 0
        self._reprompt_by: float | None = None
        self._played = False  # the latest delivered line has finished playing
        self._pending: NextLine | None = None  # last non-empty line sent, until it is spoken
        self._pending_sent_at: float = 0.0  # clock time the pending line's response went out
        # BUGS.md #14: the last line Live delivered, whether the candidate's side cut it off
        # (an echo from speakers does), and how often it was delivered again after an echo.
        self._delivered_line: NextLine | None = None
        self._line_cut_off = False
        self._echo_redeliveries = 0
        # AMI-27: the Brain's decision behind `_pending` is not applied until its line starts
        # being spoken. Words heard after it (a split answer) trigger a re-judge of the whole.
        self._uncommitted = False
        self._decided_words = 0  # transcript words the pending decision was made on
        self._decided_chunks = 0
        if hasattr(brain, "defer_commit"):
            brain.defer_commit = True
        self.report: Any = None
        self.timings: Timings = getattr(brain, "timings", None) or Timings()
        self._t_start = time.perf_counter()
        if getattr(brain, "on_question_graded", None) is None:
            brain.on_question_graded = self._on_graded

    async def _on_graded(self, result: Any) -> None:
        await self.hooks.on_question_graded(self.call.interview_id, result)

    async def run(self) -> str:
        status = "FAILED"
        iid = self.call.interview_id
        ended_sent = False
        self._rate = start_rate_limit_stats()  # 429s and fallback-model calls (summary JSON)
        try:
            log.info("loop interview=%s waiting for Live", iid)
            await asyncio.wait_for(self.bridge.connected.wait(), CONNECT_TIMEOUT_S)
            await self.bridge.send_text(BEGIN_TEXT)
            await self._progress()
            await self._stage_event()
            status = await self._main()
        except asyncio.CancelledError:
            status = "ABORTED"
            raise
        except Exception:  # noqa: BLE001  any failure ends the interview as FAILED
            log.exception("loop interview=%s failed", iid)
            status = "FAILED"
        finally:
            task = self._feedback_task
            await self.bridge.close()
            if status != "COMPLETE" and self._clock_off:
                status, ended_sent = await self._end_in_feedback_stage(status, task)
            elif task is not None and not task.done():
                task.cancel()
            if status != "COMPLETE" and not ended_sent:
                # End promptly: the page leaves now; grading already running keeps saving in
                # the background below (bounded by GRADE_TIMEOUT_S), after `ended`.
                await self.call.to_client.put({"event": "ended", "status": status})
                ended_sent = True
                log.info("loop interview=%s ended status=%s (grading continues)", iid, status)
            status, ended_sent = await self._finish(status, ended_sent)
            summary = self._summarise(status)
            await self.call.to_client.put({"event": "timings", **summary})
            if not ended_sent:
                log.info("loop interview=%s ended status=%s", iid, status)
                await self.call.to_client.put({"event": "ended", "status": status})
        return status

    async def _end_in_feedback_stage(
        self, status: str, task: asyncio.Task[str] | None
    ) -> tuple[str, bool]:
        """BUGS.md #7: the session ended (socket closed, End, a Live failure) after the last
        question. Every answer is graded, so the analysis finishes and the report is kept: the
        interview is COMPLETE if it did. While it still runs, `ended` says COMPLETE at once and
        the report page waits for the report. Returns (status, whether `ended` was sent)."""
        iid = self.call.interview_id
        ended_sent = False
        if (
            getattr(self.brain, "report_ready", None) is None
            and task is not None
            and not task.done()
        ):
            log.info("session ended (%s) during the analysis: finishing it for the report", status)
            await self.hooks.on_status(iid, "ANALYZING")
            await self.call.to_client.put({"event": "ended", "status": "COMPLETE"})
            ended_sent = True
            # BUGS.md #15: the last grade, then the analysis with its own timeout and attempts.
            bound = get_settings().GRADE_TIMEOUT_S + analysis_budget_s()
            try:
                await asyncio.wait_for(asyncio.shield(task), bound)
            except Exception:  # noqa: BLE001  timed out: no report
                log.warning("the analysis did not finish after the session ended: no report")
                task.cancel()
        if getattr(self.brain, "report_ready", None) is not None:
            log.info("session ended (%s) after the analysis: the interview is COMPLETE", status)
            return "COMPLETE", ended_sent
        log.info("session ended (%s) in the feedback stage without a report", status)
        return status, ended_sent

    def _summarise(self, status: str) -> dict[str, Any]:
        """One timings block in the log, the summary JSON and the report JSON next to it."""
        tm = self.timings
        tm.turns = list(getattr(self.bridge, "turn_log", []) or [])
        tm.done_answering = int(getattr(self.bridge, "done_answering", 0) or 0)
        tm.wall_ms = int((time.perf_counter() - self._t_start) * 1000)
        tm.rate_limits = dict(self._rate)
        if hasattr(self.brain, "profile"):
            tm.profile_fields = self.brain.profile.filled_fields()
        if not tm.questions and hasattr(self.brain, "question_rows"):
            tm.questions = self.brain.question_rows()
        summary = {"interview_id": self.call.interview_id, "status": status, **tm.summary()}
        # AMI-26: the settings an A/B run varies, so summaries can be compared side by side.
        st = get_settings()
        summary["config"] = {
            "lm_model": st.LM_MODEL,
            "live_thinking_budget": st.LIVE_THINKING_BUDGET,
            "flow_mode": st.FLOW_MODE,
            "flow_prompt": st.FLOW_PROMPT,
            "check_input": st.CHECK_INPUT,
            "check_prompt": st.CHECK_PROMPT,
            "voice_prompt": st.VOICE_PROMPT,
            "staged": bool(getattr(self.brain, "staged", False)),
            "vad_silence_ms": st.VAD_SILENCE_MS,
            "decision_deadline_s": st.DECISION_DEADLINE_S,
        }
        log.info(
            "timings interview=%s status=%s\n%s", self.call.interview_id, status, tm.format_block()
        )
        ilog = interview_log.current()
        conn = getattr(self.call, "conn", None)
        if conn is not None:
            # AMI-56: the browser side: user agent, its client log, WebSocket and WebRTC timings.
            client_log = ilog.client_log_path if ilog is not None else None
            summary["client"] = conn.summary(
                client_log.name if client_log is not None else None,
                bool(client_log is not None and client_log.exists()),
            )
        if ilog is not None:
            try:
                summary["log_file"] = str(ilog.path)
                ilog.write_summary(summary)
                if self.report is not None:
                    data = (
                        self.report.model_dump(mode="json")
                        if hasattr(self.report, "model_dump")
                        else self.report
                    )
                    ilog.write_report(data)
                log.info(
                    "interview=%s summary %s report %s",
                    self.call.interview_id,
                    ilog.summary_path.name,
                    ilog.report_path.name if self.report is not None else "-",
                )
            except OSError as e:
                log.warning("could not write interview files: %s", e)
        return summary

    async def _main(self) -> str:
        clock = self.call.clock
        while True:
            timeout, kind = self._next_deadline()
            try:
                ev = await asyncio.wait_for(self.call.inbox.get(), timeout)
            except TimeoutError:
                if kind == "complete":
                    log.warning("no playback_done for the feedback line: completing")
                    return "COMPLETE"
                if kind == "reprompt":
                    if (r := await self._reprompt_due()) is not None:
                        return r
                    continue
                if (r := await self._deadline()) is not None:
                    return r
                continue
            if isinstance(ev, ToolCall):
                await self._tool_call(ev)
            elif isinstance(ev, InputTranscript):
                self._words += len(ev.text.split())
                self._chunks.append(TranscriptChunk(text=ev.text, at=ev.at))
                clock.reset()
                log.debug("transcript words=%d clock reset", self._words)
                self._drop_unspoken_nudge("transcription arrived")
            elif isinstance(ev, MicActivity):
                # The candidate is (still) talking; the transcript comes only at the end.
                clock.reset()
                log.debug("mic activity rms=%.3f: clock reset", ev.rms)
            elif isinstance(ev, SpeechStarted):
                if self._speaking:
                    self._line_started = True
                    self._reprompt_by = None  # the line is being spoken
                await self._commit_pending(f"line started being spoken (turn {ev.turn})")
            elif isinstance(ev, TurnComplete):
                # None: a sender that cannot tell an acknowledgement from the line (mic client).
                delivered = ev.spoke if ev.delivered is None else ev.delivered
                if delivered and self._uncommitted:
                    # No SpeechStarted came (a bridge that does not send it): commit at the
                    # turn's end, and reset the answer as the bridge does when speech starts.
                    self.call.clear_answer()
                    await self._commit_pending(f"spoken turn {ev.turn} ended")
                    self._maybe_start_feedback()
                if ev.output_transcript and (ev.delivered is None or ev.delivered):
                    self.brain.record_asked_text(ev.output_transcript)
                if delivered:
                    if self._pending is not None:
                        self._delivered_line = self._pending
                    self._line_cut_off = bool(ev.interrupted)
                    self._speaking = False
                    self._pending = None
                    self._line_started = False
                    self._delivered_turn = ev.turn
                    self._last_turn, self._last_spoke_s = ev.turn, ev.spoke_s
                    self._reprompt_by = None
                    if ev.interrupted and (self._clock_off or self._ending):
                        # BUGS.md #7/#11: the candidate talked over the closing or the final
                        # line. Interrupted lines get no playback_done; count them as heard
                        # (the final line completes the interview now).
                        log.info("final-stage line %d interrupted: treated as heard", ev.turn)
                        if (r := self._playback_done()) is not None:
                            return r
                    elif self._ending and self._bridge_reports_delivery:
                        # Safety net: complete even if its playback_done never arrives.
                        self._complete_by = clock.now() + ev.spoke_s + FEEDBACK_COMPLETE_SLACK_S
                    if self._playback_pending:
                        self._playback_pending = False
                        if (r := self._playback_done()) is not None:
                            return r
                elif ev.missed_line and self._speaking and self._pending is not None:
                    self._line_missed(ev)
                elif ev.spoke:
                    log.info(
                        "turn %d was an acknowledgement %r (line pending=%s): state and clock "
                        "unchanged",
                        ev.turn,
                        ev.output_transcript,
                        self._speaking,
                    )
            elif isinstance(ev, PlaybackDone):
                if (
                    ev.turn is not None
                    and self._delivered_turn is not None
                    and ev.turn < self._delivered_turn
                ):
                    # An acknowledgement turn's marker reached after the line's turn ended.
                    log.debug(
                        "playback_done for turn %d (before the line's turn %d) ignored",
                        ev.turn,
                        self._delivered_turn,
                    )
                elif self._speaking:
                    if ev.turn is None and (
                        self._line_started or not self._bridge_reports_delivery
                    ):
                        # The client's queue drained between bursts of the line; the line's
                        # turn is not over yet. Apply it when the bridge reports the turn's end.
                        self._playback_pending = True
                        log.debug("playback_done before the spoken turn ended: deferred")
                    else:
                        # Before the line started (or for another turn): an acknowledgement
                        # played while the line is pending. State and clock stay (AMI-29).
                        log.info(
                            "playback_done for %s while the line is pending: acknowledgement, "
                            "ignored",
                            "the client" if ev.turn is None else f"turn {ev.turn}",
                        )
                elif clock.running:
                    log.debug("duplicate playback_done ignored")
                elif (r := self._playback_done()) is not None:
                    return r
            elif isinstance(ev, FeedbackReady):
                self._feedback_ready = True
                await self._save_report_early()
                await self._send_feedback_ready()
            elif isinstance(ev, ClientEnd | SocketClosed):
                log.info("client ended (%s)", type(ev).__name__)
                return "ABORTED"
            elif isinstance(ev, LiveError):
                log.error("live error: %r", ev.exc)
                return "FAILED"
            await self._stage_event()
            self._maybe_start_feedback()

    def _playback_done(self) -> str | None:
        """The candidate has heard the whole line: start (or resume) the inactivity clock."""
        clock = self.call.clock
        self._asked_at = clock.now()
        self._played = True
        if self._ending:
            self.call.set_state(
                "listening", turn=self._last_turn, spoke=f"{self._last_spoke_s:.1f}s"
            )
            return "COMPLETE"
        if self._clock_off:
            # Feedback stage: the closing line has been heard; no clock, no nudges, and the
            # interviewer is "thinking" (preparing the feedback) until it speaks (BUGS.md #10).
            self.call.set_state("thinking", turn=self._last_turn, reason="preparing feedback")
            if not self._closing_played:
                self._closing_played = True
                log.info("closing line played: waiting for the feedback")
                self._spawn_feedback_ready()
            return None
        self.call.set_state("listening", turn=self._last_turn, spoke=f"{self._last_spoke_s:.1f}s")
        clock.start()
        log.debug("playback_done: clock running, elapsed=%.1fs", clock.elapsed())
        return None

    def _next_deadline(self) -> tuple[float | None, str]:
        """Seconds to the nearest deadline and which one: the inactivity clock ("clock"), the
        feedback line's completion ("complete") or a re-prompt for an unspoken line."""
        clock = self.call.clock
        now = clock.now()
        best: tuple[float | None, str] = (clock.time_left(), "clock")
        for at, kind in ((self._complete_by, "complete"), (self._reprompt_by, "reprompt")):
            if at is not None and (best[0] is None or at - now < best[0]):
                best = (max(0.0, at - now), kind)
        return best

    def _line_missed(self, ev: TurnComplete) -> None:
        """BUGS.md #8: Live ended a turn without the pending line (no speech, an acknowledgement
        alone, an empty turn). Live often speaks the line in its next turn, so wait
        MISSED_LINE_GRACE_S before re-prompting (`_reprompt_due`)."""
        self._line_started = False
        self._playback_pending = False
        self._reprompt_by = self.call.clock.now() + MISSED_LINE_GRACE_S
        log.warning(
            "line not spoken in turn %d (heard %r): re-prompting in %.1fs unless it starts "
            "(re-prompts so far %d/%d)",
            ev.turn,
            ev.output_transcript,
            MISSED_LINE_GRACE_S,
            self._line_reprompts,
            MAX_LINE_REPROMPTS,
        )

    async def _reprompt_due(self) -> str | None:
        """The pending line is still unspoken: re-prompt Live to call next_line (the line is then
        re-delivered), at most MAX_LINE_REPROMPTS times; then continue as if it was heard (a
        closing line still leads into the feedback stage, a feedback line completes)."""
        self._reprompt_by = None
        if not self._speaking or self._pending is None or self._line_started:
            return None
        clock = self.call.clock
        if self._line_reprompts < MAX_LINE_REPROMPTS:
            self._line_reprompts += 1
            self._force_redeliver = True
            self._reprompt_by = clock.now() + REPROMPT_WAIT_S
            log.warning(
                "pending line still unspoken: re-prompting Live (%d/%d) with %r: %r",
                self._line_reprompts,
                MAX_LINE_REPROMPTS,
                REPROMPT_TEXT,
                self._pending.say,
            )
            self.timings.line_reprompts += 1
            await self.bridge.send_text(REPROMPT_TEXT)
            return None
        log.warning(
            "line never spoken after %d re-prompts: continuing as if heard: %r",
            MAX_LINE_REPROMPTS,
            self._pending.say,
        )
        self.timings.lines_given_up += 1
        self._force_redeliver = False
        await self._commit_pending("line given up after re-prompts")
        self._speaking = False
        self._pending = None
        self._line_started = False
        self._maybe_start_feedback()  # a closing line: the feedback stage goes ahead anyway
        return self._playback_done()

    async def _save_report_early(self) -> None:
        """BUGS.md #7: save the report as soon as the analysis is done, before it is spoken."""
        report = getattr(self.brain, "report_ready", None)
        if report is None or self._report_saved:
            return
        if getattr(self.brain, "analysis_failed", False):
            # BUGS.md #15: not the fallback text; the report is saved after the retry instead
            # (the report page waits for it).
            log.warning("analysis failed: the report is saved after the call's analysis retry")
            return
        self.report = report
        try:
            await self.hooks.on_report(report)
            self._report_saved = True
            log.info("report saved (analysis done; feedback still to be spoken)")
        except Exception:  # noqa: BLE001  saved again at the end if this failed
            log.exception("saving the report early failed")

    async def _stage_event(self) -> None:
        stage = getattr(self.brain, "stage", None)
        if stage and stage != self._stage_sent:
            self._stage_sent = stage
            log.info("stage event → %s", stage)
            await self.call.to_client.put({"event": "stage", "stage": stage})

    def _maybe_start_feedback(self) -> None:
        """Staged banks: once the closing decision is committed (Brain ANALYZING), stop the
        clock and prepare the spoken feedback in the background."""
        brain = self.brain
        if not getattr(brain, "staged", False) or self._feedback_task is not None:
            return
        if str(getattr(brain, "state", "")) != "ANALYZING":
            return
        self._clock_off = True
        self.call.clock.stop()
        log.info("feedback stage: clock off; preparing the spoken feedback")
        task = asyncio.create_task(brain.prepare_feedback(self.call.interview_id))
        task.add_done_callback(lambda _t: self.call.inbox.put_nowait(FeedbackReady()))
        self._feedback_task = task

    def _spawn_feedback_ready(self) -> None:
        if self._feedback_ready and not self._feedback_sent:
            asyncio.ensure_future(self._send_feedback_ready())

    async def _send_feedback_ready(self) -> None:
        """Tell Live the feedback is ready, once the closing line has been heard."""
        if self._feedback_sent or not self._feedback_ready or not self._closing_played:
            return
        self._feedback_sent = True
        log.info("sending %r", FEEDBACK_READY_TEXT)
        await self.bridge.send_text(FEEDBACK_READY_TEXT)

    async def _tool_call(self, ev: ToolCall) -> None:
        clock = self.call.clock
        clock.pause()  # next_line running / Live about to speak
        self.call.set_state("thinking", reason="next_line")
        if not ev.nudge and self._pending_is_nudge() and self._words > 0:
            # e2e bug 3: a nudge Live never spoke must not swallow the answer that followed it.
            log.info(
                "next_line with %d transcribed words while the nudge is pending: dropping the "
                "nudge and judging the answer",
                self._words,
            )
            self._pending = None
            self._speaking = False
            self._line_started = False
        if not ev.nudge and self._uncommitted and self._words > self._decided_words:
            # AMI-27 / e2e bug 4: Live split one answer into two utterances. The first part's
            # decision has not been spoken, so judge the whole answer again and replace it.
            log.info(
                "re-judging: %d new words since pending decision %r",
                self._words - self._decided_words,
                self._pending.say if self._pending else "",
            )
            discard = getattr(self.brain, "discard_pending", None)
            if discard is not None:
                discard("new words arrived before the line was spoken")
            self.timings.rejudges += 1
            self._uncommitted = False
            self._pending = None
            self._speaking = False
            self._line_started = False
            self._ending = False
        if not ev.nudge and self._force_redeliver and self._pending is None:
            # BUGS.md #8: a re-prompt went out, but the line was spoken meanwhile.
            self._force_redeliver = False
            if self._words <= self._words_at_send:
                log.info("next_line after a re-prompt, but the line was already spoken: empty say")
                await self._send(ev.id, NextLine("", kind="empty"), redelivered=True)
                if self._played:  # else playback_done moves the state on
                    self._after_empty_say()
                return
        if not ev.nudge and self._pending is not None:
            branch = self._duplicate_branch(ev.state)
            if branch == "redeliver":
                # The same line again, with the new call id; the Brain does not advance.
                self.timings.redeliveries += 1
                if self._reprompt_by is not None:
                    self._reprompt_by = clock.now() + REPROMPT_WAIT_S  # wait for it to start
                await self._send(ev.id, self._pending, redelivered=True)
                return
            if branch == "silence":
                # Live already has (or is speaking) this line: one spoken rendering is what we
                # want, so answer with nothing to say and leave the pending line as it is.
                self.timings.duplicates_silenced += 1
                await self._send(ev.id, NextLine("", kind="empty"), redelivered=True)
                if ev.state == "saying":
                    self.call.set_state("saying", reason="duplicate next_line")
                return
        words = self._words
        timing = AnswerTiming(question_asked_at=self._asked_at, chunks=list(self._chunks))
        nl = await self.brain.next_line(
            self.call.peek_answer(), nudge=ev.nudge, transcript_words=words, timing=timing
        )
        if getattr(nl, "kind", "") == "echo":
            await self._echo_only(ev)
            return
        if not ev.nudge and getattr(self.brain, "has_pending_decision", False):
            # Keep the answer until the decision commits: a split answer is re-judged whole.
            self._uncommitted = True
            self._decided_words, self._decided_chunks = words, len(timing.chunks)
        else:
            if not ev.nudge:
                self._uncommitted = False  # applied at once, or dropped by the Brain
            if words > 0:  # a real answer: consumed
                self.call.clear_answer()
                self._words, self._chunks = 0, []
        await self._send(ev.id, nl)
        if nl.say:
            self._speaking = True  # playback_done counts only after the line's turn completes
            self._playback_pending = False
            self._line_started = False
            self._line_reprompts = 0
            self._force_redeliver = False
            self._reprompt_by = None
            self._played = False
            self._words_at_send = self._words
            if not (ev.nudge and self._pending is not None):
                self._pending = nl  # a nudge never clears a pending line
                self._pending_sent_at = clock.now()
                self._line_cut_off = False
                self._echo_redeliveries = 0
        if nl.end:
            self._ending = True
        elif nl.say == "":
            self._after_empty_say()
        await self._progress()

    async def _echo_only(self, ev: ToolCall) -> None:
        """BUGS.md #14: the turn's whole transcript was the interviewer's line coming back through
        the candidate's speakers, not an answer. The echo (audio and transcript) is dropped. If
        it cut the line off, the line is delivered again, at most MAX_LINE_REPROMPTS times, and
        is pending as any sent line (#8 re-prompts it if Live skips it); else keep listening.
        An echo while another line is pending or being spoken gets an empty say."""
        self.call.clear_answer()
        self._words, self._chunks = 0, []
        line = self._delivered_line
        if self._pending is not None:
            log.warning(
                "echo-only turn while a line is pending: empty say, %r stays", self._pending.say
            )
            await self._send(ev.id, NextLine("", kind="empty"))
            if ev.state == "saying":
                self.call.set_state("saying", reason="echo-only turn")
            return
        if (
            self._line_cut_off
            and line is not None
            and line.say
            and self._echo_redeliveries < MAX_LINE_REPROMPTS
        ):
            self._echo_redeliveries += 1
            self._line_cut_off = False
            self.timings.echo_redeliveries += 1
            log.warning(
                "echo-only turn after the line was cut off: delivering it again (%d/%d): %r",
                self._echo_redeliveries,
                MAX_LINE_REPROMPTS,
                line.say,
            )
            await self._send(ev.id, line, redelivered=True)
            self._speaking = True
            self._playback_pending = False
            self._line_started = False
            self._line_reprompts = 0
            self._force_redeliver = False
            self._reprompt_by = None
            self._played = False
            self._words_at_send = 0
            self._pending = line
            self._pending_sent_at = self.call.clock.now()
            return
        log.warning(
            "echo-only turn: not an answer; keep listening (line cut off=%s, delivered again "
            "%d/%d)",
            self._line_cut_off,
            self._echo_redeliveries,
            MAX_LINE_REPROMPTS,
        )
        await self._send(ev.id, NextLine("", kind="empty"))
        self._after_empty_say()

    def _after_empty_say(self) -> None:
        clock = self.call.clock
        if self._clock_off:
            # Feedback stage (BUGS.md #10): still preparing; the candidate is not invited in.
            self.call.set_state("thinking", reason="preparing feedback")
            return
        self.call.set_state("listening", reason="empty say")
        if clock.started:
            clock.start()  # Live stays silent; keep counting

    async def _commit_pending(self, why: str) -> None:
        """The pending line is being spoken: apply its decision; later words start a new answer."""
        if not self._uncommitted:
            return
        self._uncommitted = False
        commit = getattr(self.brain, "commit_pending", None)
        if commit is not None:
            commit()
        # Words transcribed after the decision were heard after it: they belong to the next answer.
        self._chunks = self._chunks[self._decided_chunks :]
        self._words = max(0, self._words - self._decided_words)
        self._words_at_send = max(0, self._words_at_send - self._decided_words)
        self._decided_words = self._decided_chunks = 0
        log.debug("decision committed: %s", why)
        await self._progress()

    def _pending_is_nudge(self) -> bool:
        p = self._pending
        return p is not None and (getattr(p, "kind", "") == "nudge" or p.say == NUDGE_LINE)

    def _drop_unspoken_nudge(self, why: str) -> None:
        """A pending nudge is only meaningful while the candidate is silent (e2e bug 3)."""
        if self._pending_is_nudge() and self._speaking and self.call.state != "saying":
            log.info("pending nudge dropped: %s", why)
            self._pending = None
            self._speaking = False
            self._line_started = False

    def _duplicate_branch(self, state: str) -> str:
        """State-driven `next_line` while a line is pending or being spoken.

        LISTENING: a new answer, consult the Brain ("brain"). SAYING with transcribed words: the
        candidate interrupted, a new answer ("brain"). SAYING otherwise: Live is speaking the
        line, so answer with an empty say ("silence"). THINKING: the line has not started; give
        Live the same say again ("redeliver"). AMI-31: an empty say there was followed by Live
        voicing `<no speech detected>` instead of the line in 4 of 16 recorded duplicates; the
        same say led to the line, spoken once, in 14 of 16, and the bridge's transcript gate
        drops a second rendering or a placeholder either way.
        """
        assert self._pending is not None
        if self._force_redeliver and self._words <= self._words_at_send:
            self._force_redeliver = False
            log.info("next_line after a re-prompt: re-delivering pending say %r", self._pending.say)
            return "redeliver"
        if state == "thinking":
            age = self.call.clock.now() - self._pending_sent_at
            log.info(
                "duplicate next_line while THINKING %.1fs after the response: re-delivering the "
                "same say %r",
                age,
                self._pending.say,
            )
            return "redeliver"
        if state == "saying":
            if self._words > 0:
                log.info(
                    "next_line while SAYING with %d transcribed words: treating as a new answer",
                    self._words,
                )
                return "brain"
            log.info(
                "duplicate next_line while SAYING and nothing transcribed: empty say so %r is "
                "spoken once",
                self._pending.say,
            )
            return "silence"
        return "brain"

    async def _send(self, call_id: str, nl: NextLine, *, redelivered: bool = False) -> None:
        await self.bridge.send_tool_response(call_id, nl.say, nl.end)
        await self.call.to_client.put(
            {
                "event": "say",
                "text": nl.say,
                "kind": getattr(nl, "kind", "question"),  # StubBrain lines carry no kind
                "redelivered": redelivered,
            }
        )

    async def _deadline(self) -> str | None:
        clock = self.call.clock
        if not clock.nudged:
            clock.nudged = True
            left = round(clock.seconds_to_cancel(), 1)
            log.warning("silent %.0fs: nudging, %ss to cancel", clock.elapsed(), left)
            await self.call.to_client.put({"event": "inactivity_warning", "seconds_left": left})
            await self.bridge.send_text(SILENT_TEXT)
            return None
        log.warning("silent %.0fs total: cancelling", clock.elapsed())
        return "CANCELLED"

    async def _progress(self) -> None:
        position, total = self.brain.progress
        await self.call.to_client.put({"event": "progress", "position": position, "total": total})

    async def _finish(self, status: str, ended_sent: bool) -> tuple[str, bool]:
        """Saves the report (COMPLETE) or the end status. Returns (status, whether `ended` was
        sent): a failed analysis sends `ended` before its retry after the call (BUGS.md #15)."""
        iid = self.call.interview_id
        try:
            if status == "COMPLETE":
                await self.hooks.on_status(iid, "ANALYZING")
                report = await self.brain.finish(iid)
                if getattr(self.brain, "analysis_failed", False):
                    if not ended_sent:
                        # The page opens the report and waits for it (status ANALYZING).
                        await self.call.to_client.put({"event": "ended", "status": "COMPLETE"})
                        ended_sent = True
                    report = await self.brain.retry_analysis(iid)
                    self._report_saved = False  # the retried report replaces anything saved
                self.report = report
                if not self._report_saved:
                    await self.hooks.on_report(report)
                    self._report_saved = True
            else:
                await self.hooks.on_status(iid, status, ended=True)
                await self.brain.abandon(status)
                return status, ended_sent
        except Exception:  # noqa: BLE001
            log.exception("finishing interview=%s failed", iid)
            status = "FAILED"
        await self.hooks.on_status(iid, status, ended=True)
        return status, ended_sent
