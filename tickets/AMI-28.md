Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md

# AMI-28: Flow rewords the next question with the conversation's context (3 pts, high, owner-reported)

## Summary

Owner, 2026-10-23 (interview dev-3d30ae8e): "the brain isn't rewording the next questions with the context of the previously answered questions." Every transition in that run was "Thanks. <bank question>". Root causes, from the DEBUG Flow prompts in `backend/logs/interviews/2026-10-23T16-45-28_dev-3d30ae8e.log`:

1. **Speculative Flow (AMI-25) runs when a question opens**, so its prompt always says `Candidate's latest answer (transcript): (not yet available)`. Flow can never connect to the answer just given. All 7 Flow calls in the run were speculative.
2. **"Earlier answers" come only from finished grading transcripts**, so they lag: at question 2 the prompt said "none yet"; at question 3 only Q1 appeared.
3. **"Questions asked so far" is polluted**: item 1 is the whole greeting plus the question, and one item is just "Thanks." (an acknowledgement chunk recorded as asked text).

## Design (Manager decision)

- **Check ∥ Flow on every answer again (the document's design).** When `next_line` arrives with an answer, run Flow on the full current transcript in parallel with Check, as in the document. Keep the speculative Flow only as the **fallback** when the fresh Flow misses the decision deadline (better than the raw bank question). Setting `FLOW_MODE: Literal["fresh","speculative"] = "fresh"` so the old behaviour can be compared. Log which line was used (`flow:fresh`, `flow:speculative-fallback`, `flow:raw-fallback`).
- **Earlier answers from Live's transcripts, immediately.** Per closed question, keep the joined input transcript of its kept answers (main answer plus follow-up answers) and use it for "Earlier answers" without waiting for grading; when grading finishes, prefer its transcript (more accurate). Deviation from the document's template ("from finished grading"); record it in DECISIONS.md. Include the current question's answer so far in "Candidate's latest answer".
- **Clean asked text.** `record_asked_text` stores only the question part: for the greeting turn, the bank question text (not greeting + question); ignore output-transcript turns that are bare acknowledgements (≤ 4 words, no "?"); for a Flow line, store the full spoken line. "Questions asked so far" lists questions and follow-ups only.
- **Prompt variant `flow-v3-text`.** Same rules as the document's Flow prompt, plus one rule: "If the candidate's earlier answers mention something the next question can naturally build on, connect to it in a short clause (for example, 'You mentioned the cloud migration —'). Do not summarise, praise or judge it, and do not add hints." Selected by `FLOW_PROMPT=v3` (default v3; v2 kept). Never mention the candidate's name (Live mis-transcribes names: "Usan" vs "Hussain").

## Tests

- Fresh Flow receives the current answer transcript and the joined earlier transcripts before grading finishes.
- Speculative line used only when fresh Flow misses the deadline; raw question only when both are missing.
- Asked-text cleaning: greeting stored as the bank question; "Thanks." ignored; follow-up recorded.
- Prompt v3 contains the connect rule and no candidate name.

## Acceptance Criteria

- [ ] A real dev-room interview where at least half of the transitions reference something the candidate said, quoted in DECISIONS.md › Live tuning with the before/after lines
- [ ] Decision wait reported before/after (fresh Flow on the critical path), measured together with AMI-26
- [ ] `make test`, ruff, mypy, secrets check clean; `make calibrate` unaffected
