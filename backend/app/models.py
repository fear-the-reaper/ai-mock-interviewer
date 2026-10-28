"""Pydantic models: bank, rubric, thought-process outputs, grading, report."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any, ClassVar, Literal, Protocol

from pydantic import BaseModel, Field, computed_field, model_validator
from pydantic.json_schema import SkipJsonSchema

Action = Literal["move_on", "follow_up", "clarify"]
IntroAction = Literal["ask", "done"]
QuestionStatus = Literal["graded", "no_answer", "ungraded"]
NameSource = Literal["account"]  # AMI-32: always the account or the dev room's name field


class _HasId(Protocol):
    id: str


def _unique_ids(items: Sequence[_HasId], what: str) -> None:
    ids = [i.id for i in items]
    if len(ids) != len(set(ids)):
        raise ValueError(f"{what} ids must be unique")


class Question(BaseModel):
    id: str = Field(min_length=1)
    text: str = Field(min_length=1)
    key_points: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)  # AMI-37: the question's categories


_PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")
_ALLOWED_PLACEHOLDERS = {"name_clause", "question_count"}
_NUMBER_WORDS = [
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
]


def _check_placeholders(text: str, where: str) -> None:
    unknown = set(_PLACEHOLDER.findall(text)) - _ALLOWED_PLACEHOLDERS
    if unknown:
        raise ValueError(f"{where}: unknown placeholder(s) {sorted(unknown)}")


def render_template(text: str, *, name: str | None = None, question_count: int = 0) -> str:
    """docs/interview-stages.md §3: `{name_clause}` → ", Hussain" or nothing; `{question_count}`
    → the number in words (spoken)."""
    clause = f", {name}" if name else ""
    count = (
        _NUMBER_WORDS[question_count]
        if 0 <= question_count < len(_NUMBER_WORDS)
        else str(question_count)
    )
    return text.replace("{name_clause}", clause).replace("{question_count}", count)


class IntroBlock(BaseModel):
    """Optional intro stage (docs/interview-stages.md §3). Banks without it run as before."""

    opening: str = Field(min_length=1)
    question: str = Field(min_length=1)
    max_followups: int = Field(default=2, ge=0, le=2)

    @model_validator(mode="after")
    def _templates(self) -> IntroBlock:
        _check_placeholders(self.opening, "intro.opening")
        _check_placeholders(self.question, "intro.question")
        return self


class QuestionBank(BaseModel):
    title: str
    greeting: str = ""  # banks with an `intro` block use intro.opening instead
    closing: str
    questions: list[Question] = Field(min_length=1)
    intro: IntroBlock | None = None
    # AMI-38: the interviewer persona (style only) for Check, Flow and the analysis; "" = default.
    persona: str = ""
    # AMI-38: the greeting is a session's stored opening, which already ends with question 1.
    greeting_has_question: bool = False

    @model_validator(mode="after")
    def _ids(self) -> QuestionBank:
        _unique_ids(self.questions, "question")
        if self.intro is None and not self.greeting.strip():
            raise ValueError("a bank without an intro block needs a greeting")
        _check_placeholders(self.closing, "closing")
        _check_placeholders(self.greeting, "greeting")
        return self


class Criterion(BaseModel):
    id: str = Field(min_length=1)
    name: str
    weight: float = Field(gt=0)
    description: str


class Rubric(BaseModel):
    title: str
    criteria: list[Criterion] = Field(min_length=1)

    @model_validator(mode="after")
    def _ids(self) -> Rubric:
        _unique_ids(self.criteria, "criterion")
        return self


class CheckOutput(BaseModel):
    reason: str
    relevant: bool
    action: Action
    say: str
    # check-v3 (docs/interview-stages.md §4.3): one factual sentence about this answer, kept
    # per question and fed to later Check and Flow calls. Empty from check-v2.
    note: str = ""


class CandidateProfile(BaseModel):
    """docs/interview-stages.md §2: built in the intro, every field optional, never guessed."""

    name: str | None = None
    name_source: NameSource | None = None
    current_role: str | None = None
    experience: str | None = None
    industry: str | None = None
    notable_work: list[str] = Field(default_factory=list)
    target_role: str | None = None
    other: list[str] = Field(default_factory=list)

    SCALARS: ClassVar[tuple[str, ...]] = ("current_role", "experience", "industry", "target_role")
    LISTS: ClassVar[tuple[str, ...]] = ("notable_work", "other")

    def filled_fields(self) -> list[str]:
        out = [f for f in ("name", *self.SCALARS) if (getattr(self, f) or "").strip()]
        return out + [f for f in self.LISTS if getattr(self, f)]

    def lines(self, *, include_name: bool = False) -> list[str]:
        """ "field: value" lines for prompts (the name is given on its own line by default)."""
        out: list[str] = []
        if include_name and self.name:
            out.append(f"name: {self.name}")
        for f in self.SCALARS:
            v = (getattr(self, f) or "").strip()
            if v:
                out.append(f"{f}: {v}")
        for f in self.LISTS:
            items = [i.strip() for i in getattr(self, f) if i and i.strip()]
            if items:
                out.append(f"{f}: " + "; ".join(items))
        return out

    def merged(self, update: CandidateProfile) -> CandidateProfile:
        """Merge an intro-check update: a stated value replaces the old one (the candidate may
        correct it), an omitted one never drops it; lists are unions in order. The name is never
        taken from the intro (AMI-32: it is mandatory and comes from the account)."""
        data = self.model_dump()
        for f in self.SCALARS:
            v = (getattr(update, f) or "").strip()
            if v:
                data[f] = v
        for f in self.LISTS:
            seen = {i.strip().lower() for i in data[f]}
            for item in getattr(update, f):
                key = item.strip().lower()
                if key and key not in seen:
                    data[f].append(item.strip())
                    seen.add(key)
        return CandidateProfile.model_validate(data)


class IntroProfile(BaseModel):
    """What the intro check may return for the profile (the source is set by the backend)."""

    name: str | None = None
    current_role: str | None = None
    experience: str | None = None
    industry: str | None = None
    notable_work: list[str] = Field(default_factory=list)
    target_role: str | None = None
    other: list[str] = Field(default_factory=list)

    def as_profile(self) -> CandidateProfile:
        return CandidateProfile.model_validate(self.model_dump())


class IntroCheckOutput(BaseModel):
    """intro-v1 (docs/interview-stages.md §4.2)."""

    reason: str
    profile: IntroProfile
    action: IntroAction
    say: str


class FlowOutput(BaseModel):
    say: str


class CriterionScore(BaseModel):
    id: str
    score: int = Field(ge=1, le=5)
    evidence: list[str] = Field(default_factory=list)
    reason: str = ""


class GradeOutput(BaseModel):
    transcript: str
    criteria: list[CriterionScore]
    covered_points: list[str] = Field(default_factory=list)
    missed_points: list[str] = Field(default_factory=list)
    should_have_said: list[str] = Field(default_factory=list)
    avoid_saying: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _drop_unquoted_evidence(self) -> GradeOutput:
        # "Each evidence quote must appear in the transcript; the backend drops any that don't."
        t = self.transcript.casefold()
        for c in self.criteria:
            c.evidence = [q for q in c.evidence if q and q.casefold() in t]
        return self


ImprovementStatus = Literal["new", "repeated", "improving"]


class Improvement(BaseModel):
    text: str
    how_to_fix: str
    question_ids: list[str] = Field(default_factory=list)
    # AMI-43 (analyze-v4). Stored and returned; hidden from the v1-v3 response schemas, which
    # stay as they were (analyze-v4 uses ImprovementV4). Defaults keep v3 reports loading.
    why: SkipJsonSchema[str] = ""
    quote: SkipJsonSchema[str] = ""  # verbatim from a transcript, or "" (dropped otherwise)
    steps: SkipJsonSchema[list[str]] = Field(default_factory=list)
    stronger_version: SkipJsonSchema[str] = ""
    status: SkipJsonSchema[ImprovementStatus] = "new"
    # AMI-44: a stable id ("<session_id>:<index>"; derived on read for older reports) and the id
    # of the earlier improvement this one carries on, or None.
    id: SkipJsonSchema[str] = ""
    continues: SkipJsonSchema[str | None] = None


class AddressedImprovement(BaseModel):
    """analyze-v3: one improvement suggested in the previous attempt, judged on this one."""

    text: str
    addressed: Literal["yes", "partly", "no"]
    evidence: str = ""
    # AMI-44: the judged improvement's stable id (analyze-v5; "" on older reports)
    id: SkipJsonSchema[str] = ""


class ProgressOutput(BaseModel):
    """analyze-v3 (AMI-41): how this attempt compares with earlier ones; text only, no numbers
    (the backend computes the deltas). Empty when there is no earlier attempt."""

    summary: str = ""
    improved: list[str] = Field(default_factory=list)
    unchanged: list[str] = Field(default_factory=list)
    addressed_previous_improvements: list[AddressedImprovement] = Field(default_factory=list)


class AnalysisOutput(BaseModel):
    summary: str
    strengths: list[str] = Field(default_factory=list)
    improvements: list[Improvement] = Field(default_factory=list)
    say_more: list[str] = Field(default_factory=list)
    avoid_saying: list[str] = Field(default_factory=list)
    # analyze-v2 (docs/interview-stages.md §4.5): what the interviewer says aloud at the end.
    spoken_feedback: str = ""
    # analyze-v3 (AMI-41): a neutral account of what was discussed, and progress across attempts.
    interview_summary: str = ""
    progress: ProgressOutput = Field(default_factory=ProgressOutput)
    # AMI-43 (analyze-v4): one sentence per criterion and per question, keyed by id. Hidden
    # from the response schemas (Gemini schemas have no maps; v4 returns lists, see below).
    criterion_notes: SkipJsonSchema[dict[str, str]] = Field(default_factory=dict)
    question_notes: SkipJsonSchema[dict[str, str]] = Field(default_factory=dict)


def _norm_quote(text: str) -> str:
    t = text.replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"')
    t = t.replace("\u201d", '"').casefold()
    return " ".join(t.split())


def verbatim_quote(quote: str, transcripts: list[str]) -> str:
    """AMI-43: the quote if it appears in one of the transcripts (case, spacing and curly quotes
    ignored, surrounding quote marks and a trailing ellipsis stripped), else "": the same rule
    as grade evidence."""
    q = quote.strip().strip("\"'\u201c\u201d\u2018\u2019").strip()
    q = q.removesuffix("\u2026").removesuffix("...").strip()
    if not q:
        return ""
    needle = _norm_quote(q)
    return q if any(needle in _norm_quote(t) for t in transcripts if t) else ""


class ImprovementV4(BaseModel):
    """analyze-v4's improvement as the model returns it."""

    text: str
    how_to_fix: str
    question_ids: list[str] = Field(default_factory=list)
    why: str = ""
    quote: str = ""
    steps: list[str] = Field(default_factory=list)
    stronger_version: str = ""
    status: ImprovementStatus = "new"


class ImprovementV5(ImprovementV4):
    """analyze-v5 (AMI-44): plus the id of the earlier improvement it carries on ("" = none)."""

    continues: str = ""


class AddressedImprovementV5(BaseModel):
    id: str
    text: str = ""
    addressed: Literal["yes", "partly", "no"]
    evidence: str = ""


class ProgressOutputV5(BaseModel):
    summary: str = ""
    improved: list[str] = Field(default_factory=list)
    unchanged: list[str] = Field(default_factory=list)
    addressed_previous_improvements: list[AddressedImprovementV5] = Field(default_factory=list)


class CriterionNote(BaseModel):
    criterion_id: str
    note: str


class QuestionNote(BaseModel):
    question_id: str
    note: str


class AnalysisV4Output(BaseModel):
    """analyze-v4's response schema (AMI-43): AnalysisOutput's fields, the richer improvements and
    the notes as lists (no maps in Gemini schemas). `to_analysis` makes the stored shape."""

    summary: str
    strengths: list[str] = Field(default_factory=list)
    improvements: list[ImprovementV4] = Field(default_factory=list)
    say_more: list[str] = Field(default_factory=list)
    avoid_saying: list[str] = Field(default_factory=list)
    spoken_feedback: str = ""
    interview_summary: str = ""
    progress: ProgressOutput = Field(default_factory=ProgressOutput)
    criterion_notes: list[CriterionNote] = Field(default_factory=list)
    question_notes: list[QuestionNote] = Field(default_factory=list)

    def to_analysis(
        self,
        *,
        transcripts: list[str],
        criterion_ids: list[str],
        question_ids: list[str],
        has_previous: bool,
    ) -> AnalysisOutput:
        """Quotes not found in a transcript are dropped; at most 3 improvements and 3 steps; the
        status is "new" without an earlier attempt; notes keep known ids only."""
        improvements = [
            Improvement(
                text=i.text,
                how_to_fix=i.how_to_fix,
                question_ids=[q for q in i.question_ids if q in question_ids],
                why=i.why.strip(),
                quote=verbatim_quote(i.quote, transcripts),
                steps=[s.strip() for s in i.steps if s.strip()][:3],
                stronger_version=i.stronger_version.strip(),
                status=i.status if has_previous else "new",
            )
            for i in self.improvements[:3]
        ]
        return AnalysisOutput(
            summary=self.summary,
            strengths=self.strengths,
            improvements=improvements,
            say_more=self.say_more,
            avoid_saying=self.avoid_saying,
            spoken_feedback=self.spoken_feedback,
            interview_summary=self.interview_summary,
            progress=self.progress,
            criterion_notes={
                n.criterion_id: n.note.strip()
                for n in self.criterion_notes
                if n.criterion_id in criterion_ids and n.note.strip()
            },
            question_notes={
                n.question_id: n.note.strip()
                for n in self.question_notes
                if n.question_id in question_ids and n.note.strip()
            },
        )


class DeliveryMetrics(BaseModel):
    answer_seconds: float = 0
    words: int = 0
    words_per_minute: float = 0
    time_to_first_word_s: float | None = None
    fillers_per_100_words: float = 0
    followups_needed: int = 0


class QuestionResult(BaseModel):
    position: int
    question_id: str
    asked_text: str
    followups: list[str] = Field(default_factory=list)
    result: GradeOutput | None = None
    score: float | None = None
    metrics: DeliveryMetrics | None = None
    status: QuestionStatus
    prompt_version: str | None = None


class OpeningOutput(BaseModel):
    """opening-v1: the persona's introduction (question 1 is appended by the backend) and the
    closing line."""

    introduction: str
    closing: str


class Report(BaseModel):
    # The session id (AMI-37 renamed one attempt to a "session"; the field keeps its old name so
    # the report JSON stays as it was, and `session_id` carries the same value).
    interview_id: str
    overall_score: float | None
    criteria: dict[str, float]
    questions: list[QuestionResult]
    analysis: AnalysisOutput
    prompt_version: str
    # AMI-41 (stored on the report row): the neutral summary, the model's progress text (null
    # without an earlier attempt) and the backend's score deltas
    # {overall: {vs_previous, vs_first}, criteria: {id: {vs_previous, vs_first}}}.
    interview_summary: str | None = None
    progress: dict[str, Any] | None = None
    deltas: dict[str, Any] | None = None
    # AMI-43, computed by the backend (not stored): the delivery bands from questions[].metrics,
    # and up to 3 library questions to practise next (set by GET /sessions/{id}/report).
    delivery_summary: dict[str, Any] | None = None
    practise_next: list[dict[str, Any]] | None = None
    # AMI-45, computed on read: progress across every session up to this one (see app/tracks.py)
    tracking: dict[str, Any] | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def session_id(self) -> str:
        return self.interview_id


def lowest_grade(rubric: Rubric, transcript: str = "") -> GradeOutput:
    """Score 1 on every criterion: used when a question closes with no relevant answer."""
    return GradeOutput(
        transcript=transcript,
        criteria=[
            CriterionScore(id=c.id, score=1, reason="no relevant answer") for c in rubric.criteria
        ],
    )


def load_bank(path: str | Path) -> QuestionBank:
    return QuestionBank.model_validate(json.loads(Path(path).read_text()))


def load_rubric(path: str | Path) -> Rubric:
    return Rubric.model_validate(json.loads(Path(path).read_text()))


class AnalysisV5Output(AnalysisV4Output):
    """analyze-v5's response schema (AMI-44): v4 plus `continues` on each improvement and the
    previous improvements judged by id."""

    improvements: list[ImprovementV5] = Field(default_factory=list)  # type: ignore[assignment]
    progress: ProgressOutputV5 = Field(default_factory=ProgressOutputV5)  # type: ignore[assignment]

    def to_analysis_v5(
        self,
        *,
        session_id: str,
        transcripts: list[str],
        criterion_ids: list[str],
        question_ids: list[str],
        previous: dict[str, str],
    ) -> AnalysisOutput:
        """v4's checks, plus: each improvement gets its stable id; `continues` must name an
        earlier improvement (`previous`: id → text), else it is dropped; the status follows it
        ("new" exactly when nothing is continued); judgements keep known ids only."""
        base = AnalysisV4Output.model_validate(
            self.model_dump(exclude={"improvements", "progress"})
            | {"improvements": [i.model_dump(exclude={"continues"}) for i in self.improvements]}
        ).to_analysis(
            transcripts=transcripts,
            criterion_ids=criterion_ids,
            question_ids=question_ids,
            has_previous=bool(previous),
        )
        for i, (imp, raw) in enumerate(zip(base.improvements, self.improvements[:3], strict=True)):
            imp.id = f"{session_id}:{i}"
            cont = raw.continues.strip()
            imp.continues = cont if cont in previous else None
            if imp.continues is None:
                imp.status = "new"
            elif imp.status == "new":
                imp.status = "repeated"
        base.progress = ProgressOutput(
            summary=self.progress.summary,
            improved=self.progress.improved,
            unchanged=self.progress.unchanged,
            addressed_previous_improvements=[
                AddressedImprovement(
                    id=a.id,
                    text=a.text or previous[a.id],
                    addressed=a.addressed,
                    evidence=a.evidence,
                )
                for a in self.progress.addressed_previous_improvements
                if a.id in previous
            ],
        )
        return base
