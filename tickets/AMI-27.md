Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md

# AMI-27: Commit decisions on speech; re-judge split answers (3 pts, high)

## Summary

Live's end-of-speech detection can split one answer into two utterances, each producing a `next_line` call. Today the first call's decision commits immediately (follow-up used, question closed, grading started, next question opened) and the second call, which brings new words, is answered with an empty line by the duplicate rule, so the planned line is lost (tests/e2e/BUGS.md #4, interview dev-704df1e5). The document defines the current answer as "everything heard since Live's last turn began", so the whole answer must be judged.

## Design

- The Brain's `next_line` returns a **pending decision** without mutating question state. A pending decision holds the action, the line, and everything needed to apply it.
- The decision **commits** when its line starts being spoken (bridge THINKING→SAYING for that response) or immediately when the line is empty. Commit applies the state change: follow-up count, clarify count, question close, grading start with the kept answers, next question opened, speculative Flow started.
- A `next_line` call that arrives while a decision is pending and **new transcript words have arrived since that decision** discards the pending decision and re-judges the full answer (all words since Live's last turn began). Log `re-judging: N new words since pending decision`.
- A `next_line` call with no new words while a decision is pending keeps today's behaviour (re-deliver or silence per the duplicate rule).
- Nudges never commit question state.
- If the session ends with a pending, unspoken decision, it is discarded; `finish()`/`abandon()` behave as if it never happened.

## Tests

- Split answer: decision A pending → new words → second call → Brain judges the joined transcript → only decision B commits; follow-up budget used once.
- Decision commits on THINKING→SAYING; nothing changes before that (no grading task, question still open).
- move_on pending then re-judged as follow_up: no grading started, next question not opened, speculative Flow unchanged.
- Empty-line decision commits immediately.
- Session ends with a pending decision: discarded, report unaffected.
- Real Live: reproduce with an answer containing a 2–3 s pause; confirm one judged decision for the whole answer and the line is heard.

## Acceptance Criteria

- [ ] BUGS.md #4 reproduced on real Live before the fix and fixed after
- [ ] `make test`, ruff, mypy, secrets check clean
- [ ] DECISIONS.md line; plan row Done
