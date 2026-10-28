Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md
Design: docs/interview-stages.md (authoritative for this ticket)

# AMI-30: Interview stages (intro, questions, feedback) with context-carrying prompts (8 pts, owner decision)

## Summary

Owner, 2026-10-23: "write a better prompt alongside states regarding where we are in the interview i.e the intro stage (taking the name, role and stuff), then the actual interview questions (we use the answers received from previous answers and stages), and the final feedback one." Implement docs/interview-stages.md exactly: the INTRO / SESSION / ANALYZING / FEEDBACK stages, the candidate profile and answer notes, the bank `intro` block with `general-bank-v2.json`, and the prompts voice-v2, intro-v1, check-v3, flow-v4, analyze-v2 (spoken_feedback).

## Implementation Steps

1. Models: `CandidateProfile`, `IntroCheckOutput`, `CheckOutput.note`, `AnalysisOutput.spoken_feedback`, bank `intro` block (optional, validated), `{name_clause}` / `{question_count}` rendering.
2. Prompts: new versioned modules for the five prompts in §4 of the design, text verbatim; old versions kept and selectable (`FLOW_PROMPT`, `CHECK_PROMPT`, `VOICE_PROMPT`) for A/B.
3. Brain: `INTRO` stage with the intro check (≤ `max_followups`), profile merge, Flow into question 1; notes stored per question from Check; profile and notes passed to Check and Flow; ungraded intro excluded from scores.
4. Loop and bridge: `[feedback ready]` text turn when the analysis is done; next_line in `ANALYZING/FEEDBACK` returns the spoken feedback line with `end: true`; inactivity clock and nudges off from the closing line; COMPLETE after the feedback line's playback; `stage` event to the client (`intro` | `questions` | `feedback`).
5. Name: profile name from the account or dev-room field (from the current Backend task); intro asks only when unknown.
6. Logging and summary per §5 of the design (stage transitions, profile, notes, `anchored`).
7. `make flow-replay` extended to render v4 with profile and notes reconstructed from the log.
8. `DEV_BANK` default → `samples/general-bank-v2.json`.

## Tests

Stage transitions; intro check ask/done and follow-up limit; profile merge never drops fields; Check note stored and fed forward; Flow v4 prompt contains profile, notes, full latest answer, name rule; intro not graded; feedback trigger, spoken line built with the backend's overall score; analysis failure fallback line; clock off after closing; banks without `intro` behave as before.

## Acceptance Criteria

- [ ] Flow replay table on the owner's logs, judged by the owner
- [ ] A real dev-room smoke run reaches FEEDBACK and the spoken feedback is heard (agent verifies the line is sent and spoken; the owner does the full live test)
- [ ] `make test`, ruff, mypy, secrets clean; `make calibrate` green (calibration keeps `general-bank.json`)
- [ ] DECISIONS.md: the three spec deviations (intro chat, spoken feedback, context-anchored Flow) as owner decisions
