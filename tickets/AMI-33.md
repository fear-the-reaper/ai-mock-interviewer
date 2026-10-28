Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md

# AMI-33: Staged bank format in the app (intro block) (2 pts)

## Summary

`frontend/src/lib/validate.ts` still requires `greeting`, so banks with an `intro` block (the dev default, samples/general-bank-v2.json) are rejected on upload. Mirror the backend model exactly: `greeting` optional when `intro` exists; `intro` needs `opening` and `question` strings, `max_followups` 0–2; `{name_clause}`/`{question_count}` allowed placeholders; unknown placeholders rejected. `/banks` list shows "Intro + N questions". `/interviews/new` shows whether the chosen bank has an intro. Vitest with general-bank-v2.json as a fixture (copy, not import from backend/).

## Acceptance Criteria

- [ ] Behaviour above implemented on every side it names, with tests
- [ ] No real model calls by agents (owner rule); fake LM and fake bridges only
- [ ] `make test`, ruff, mypy, `npm run check`, `npm run lint`, secrets check clean
- [ ] DECISIONS.md line for each choice
