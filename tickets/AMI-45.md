Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md
Design: docs/design/prototype/Report.dc.html, the "Progress across your sessions" section and "What you talked about"
Builds on: AMI-44 (improvement ids, `continues`, threads)

# AMI-45: The report is the evaluation: all previous sessions in, progress tracking out (5 pts)

## Summary

Owner, 2026-10-26: "the report and the analysis are the same thing basically. The final evaluation would be <all prev session data> + <new session data> → our LLM → report/evaluation with proper tracking of what improved, what did not, and all the other things we discussed before."

So there is no separate Analysis page. The sidebar's Analysis link opens the latest report. Each report carries the tracking as of that session.

## Acceptance Criteria

### Backend

- [ ] **All previous sessions go into the analysis.** AMI-44 sent the last 3 same-interview attempts plus the last 5 other sessions. Send every earlier completed session of the user instead, newest first.
  - For each session: date, interview title, overall score, criteria by name, `interview_summary`, and its improvements with id, text and status.
  - No transcripts.
  - Keep a safety cap of 20 sessions, with a log line when it applies.
  - The same-interview deltas stay as they are.
- [ ] **`tracking` on `GET /sessions/{id}/report`, computed at read time from the user's sessions up to and including this one**, so an old report shows the tracking as of its own date:
  - `timeline`: every completed session up to this one, oldest first, this session flagged. Each entry carries date, interview title and overall score.
  - `improved`: threads resolved or improving as of this session, each with a one-line `detail` built in code. Example: "Resolved. Last came up on 23 Oct." Improving threads use the model's judgement and evidence.
  - `not_improved`: threads still open that came up again this session, or earlier and not addressed. Each has a count ("came up in 5 of 6 sessions") and links to this report's improvement index when it is one of them.
  - `new`: improvements first seen this session.
  - For each thread: the session ids it appeared in, so the frontend can draw a dot per session.
- [ ] `progress.summary` (the model's text) still comes back for the paragraph under the chart. Adjust the prompt so it covers every earlier session, not only the same interview.
- [ ] Pin the `tracking` shape in Shared Contracts. `GET /api/me/progress` may stay, but nothing in the UI needs it.
- [ ] Tests:
  - every earlier session goes in, and the cap applies;
  - tracking as of an older report excludes later sessions;
  - the grouping into improved, not improved and new;
  - v1, v3 and v4 reports still load.
- [ ] No Gemini or Live calls by agents. Give the owner the replay command. `make test`, ruff, mypy and the secrets check are clean. One DECISIONS.md line per choice.

### Frontend (after the owner approves the prototype)

- [ ] **Report, right after the header, "Progress across your sessions":**
  - a score line over every session, today highlighted, with a hover or focus tooltip giving interview, date and score;
  - the progress summary;
  - three groups: Improved, Not improved yet, New this time. Each row has a title, a detail line and a dot per session. Empty groups are hidden.
  - This replaces the old per-interview progress section.
- [ ] **"What you talked about"** (`interview_summary`) is back in the header, under the verdict.
- [ ] Analysis in the sidebar opens the latest report, as now. There is no separate Analysis page.
- [ ] Reports without `tracking` (older backends) hide the section cleanly.
- [ ] Unit tests for the grouping, the dots and the fallbacks. `npm run check`, `npm run lint`, the tests and `test:layout` pass.
