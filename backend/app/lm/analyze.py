"""Final analysis: one call per interview, text only, never numbers."""

from __future__ import annotations

import json

from app.config import get_settings
from app.lm import client
from app.lm.client import LMTiming
from app.lm.prompts import analyze as prompt
from app.log import get_logger
from app.models import AnalysisOutput, AnalysisV4Output, AnalysisV5Output, QuestionResult

log = get_logger("lm")

TEMPERATURE = 0.0
# BUGS.md #15: two attempts in the call (the candidate is waiting for the spoken feedback); a
# failure is tried once more after the call (`Brain.retry_analysis`).
ANALYSIS_RETRIES = 1


def analysis_budget_s(retries: int = ANALYSIS_RETRIES) -> float:
    """The longest one in-call analysis can take: every attempt times out, plus the pauses
    between attempts (client.call_timed sleeps 0.5 s x attempt) and a few seconds of slack."""
    return (retries + 1) * get_settings().ANALYSIS_TIMEOUT_S + 0.25 * retries * (retries + 1) + 5


async def run_analyze_timed(
    questions: list[QuestionResult],
    criteria_avg: dict[str, float],
    overall: float | None,
    *,
    spoken: bool = False,
    candidate_name: str | None = None,
    profile: dict[str, object] | None = None,
    answer_context: dict[str, dict[str, str]] | None = None,
    persona: str | None = None,
    previous_attempts: list[dict[str, object]] | None = None,
    criteria_names: dict[str, str] | None = None,
    transcripts: list[str] | None = None,
    other_sessions: list[dict[str, object]] | None = None,
    previous_improvements: list[dict[str, object]] | None = None,
    session_id: str = "",
    earlier_sessions: list[dict[str, object]] | None = None,
    open_areas: list[dict[str, object]] | None = None,
    timeout_s: float | None = None,
    retries: int = ANALYSIS_RETRIES,
) -> tuple[AnalysisOutput, LMTiming]:
    """`spoken` (feedback stage) uses analyze-v2, which adds `spoken_feedback`; the name and
    profile are then part of the payload so the spoken summary can address the candidate.
    Each attempt gets `timeout_s` (default ANALYSIS_TIMEOUT_S, BUGS.md #15)."""
    timeout = timeout_s or get_settings().ANALYSIS_TIMEOUT_S
    payload: dict[str, object] = {
        "overall_score": overall,
        "criteria_averages": criteria_avg,
        "questions": [
            {**q.model_dump(mode="json"), **(answer_context or {}).get(q.question_id, {})}
            for q in questions
        ],
    }
    if spoken:
        payload = {"candidate_name": candidate_name, "candidate_profile": profile or {}, **payload}
    version = get_settings().ANALYZE_PROMPT.lower() if spoken else "v1"
    if version in ("v3", "v4", "v5") and previous_attempts:
        payload["previous_attempts"] = previous_attempts  # AMI-41: up to three, oldest first
    if version == "v6":
        # AMI-45: every earlier completed session (newest first) and the areas still open
        payload["criteria"] = [
            {"id": cid, "name": (criteria_names or {}).get(cid, cid)} for cid in criteria_avg
        ]
        if earlier_sessions:
            payload["earlier_sessions"] = earlier_sessions
        if open_areas:
            payload["open_areas"] = open_areas
        known: dict[str, str] = {}
        for e in earlier_sessions or []:
            for imp in e.get("improvements") or []:  # type: ignore[attr-defined]
                known[str(imp["id"])] = str(imp.get("text") or "")
        for a in open_areas or []:
            known[str(a["id"])] = str(a.get("text") or "")
        text = json.dumps(payload, indent=1)
        _log_input(version, payload, text, timeout, retries)
        out6, t = await client.call_timed(
            prompt.system_v6(persona),
            [prompt.user(text)],
            AnalysisV5Output,
            TEMPERATURE,
            timeout_s=timeout,
            retries=retries,
        )
        return (
            out6.to_analysis_v5(
                session_id=session_id,
                transcripts=transcripts or [],
                criterion_ids=list(criteria_avg),
                question_ids=[q.question_id for q in questions],
                previous=known,
            ),
            t,
        )
    if version == "v5":
        # AMI-44: the other recent sessions (any interview) and every earlier improvement by id
        payload["criteria"] = [
            {"id": cid, "name": (criteria_names or {}).get(cid, cid)} for cid in criteria_avg
        ]
        if other_sessions:
            payload["other_sessions"] = other_sessions
        if previous_improvements:
            payload["previous_improvements"] = previous_improvements
        text = json.dumps(payload, indent=1)
        _log_input(version, payload, text, timeout, retries)
        out5, t = await client.call_timed(
            prompt.system_v5(persona),
            [prompt.user(text)],
            AnalysisV5Output,
            TEMPERATURE,
            timeout_s=timeout,
            retries=retries,
        )
        return (
            out5.to_analysis_v5(
                session_id=session_id,
                transcripts=transcripts or [],
                criterion_ids=list(criteria_avg),
                question_ids=[q.question_id for q in questions],
                previous={
                    str(p["id"]): str(p.get("text") or "") for p in previous_improvements or []
                },
            ),
            t,
        )
    if version == "v4":
        # AMI-43: the criteria by id and name, for one note each
        payload["criteria"] = [
            {"id": cid, "name": (criteria_names or {}).get(cid, cid)} for cid in criteria_avg
        ]
        text = json.dumps(payload, indent=1)
        _log_input(version, payload, text, timeout, retries)
        out, t = await client.call_timed(
            prompt.system_v4(persona),
            [prompt.user(text)],
            AnalysisV4Output,
            TEMPERATURE,
            timeout_s=timeout,
            retries=retries,
        )
        analysis = out.to_analysis(
            transcripts=transcripts or [],
            criterion_ids=list(criteria_avg),
            question_ids=[q.question_id for q in questions],
            has_previous=bool(previous_attempts),
        )
        dropped = sum(
            1
            for a, b in zip(out.improvements[:3], analysis.improvements, strict=True)
            if a.quote and not b.quote
        )
        if dropped:
            log.info("analyze-v4: %d quote(s) not found in the transcripts dropped", dropped)
        return analysis, t
    system = (
        prompt.system_v3(persona)
        if version == "v3"
        else prompt.SYSTEM_V2
        if spoken
        else prompt.SYSTEM
    )
    text = json.dumps(payload, indent=1)
    _log_input(version, payload, text, timeout, retries)
    return await client.call_timed(
        system,
        [prompt.user(text)],
        AnalysisOutput,
        TEMPERATURE,
        timeout_s=timeout,
        retries=retries,
    )


def _log_input(
    version: str, payload: dict[str, object], text: str, timeout: float, retries: int
) -> None:
    """BUGS.md #15: the analysis input grows with the user's history; log its size."""
    log.info(
        "analysis input version=%s questions=%d earlier_sessions=%d open_areas=%d "
        "previous_attempts=%d other_sessions=%d chars=%d timeout=%.0fs attempts=%d",
        version,
        len(payload.get("questions") or []),  # type: ignore[arg-type]
        len(payload.get("earlier_sessions") or []),  # type: ignore[arg-type]
        len(payload.get("open_areas") or []),  # type: ignore[arg-type]
        len(payload.get("previous_attempts") or []),  # type: ignore[arg-type]
        len(payload.get("other_sessions") or []),  # type: ignore[arg-type]
        len(text),
        timeout,
        retries + 1,
    )


async def run_analyze(
    questions: list[QuestionResult], criteria_avg: dict[str, float], overall: float | None
) -> AnalysisOutput:
    out, _ = await run_analyze_timed(questions, criteria_avg, overall)
    return out
