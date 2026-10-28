Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md
Design (authoritative): docs/wave10-product.md §1

# AMI-36: Accounts: full sign-up, profile, progression and loaders (5 pts)

## Summary

Owner request after the first manual pass (2026-10-24). Backend: profiles table and RLS in migration 0003 (or 0004 if cleaner), POST /sessions returns 422 profile_required without a profile row, the interviewer greets by first_name. Frontend: sign-up fields (first name, last name, date of birth, country picker), spinners and disabled buttons on every submit, /signup/check-email with resend, /auth/confirmed, Complete-your-profile page for existing accounts, inline field errors.

## Acceptance Criteria

- [ ] Everything in docs/wave10-product.md §1 for this ticket, with tests
- [ ] No Gemini or Gemini Live calls by agents (CLAUDE.md rule 8); Supabase calls allowed
- [ ] `make test`, ruff, mypy, `npm run check`, `npm run lint`, secrets check clean
- [ ] DECISIONS.md line per choice; deviations from the design reported to the Manager
