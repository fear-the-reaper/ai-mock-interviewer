Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md
Owners: Frontend (app), Backend (API title, dev room)

# AMI-65: Rename the app to AMI (1 pt)

## Why

The owner's product name is **AMI** (said "Amy"), by Shahmat Industries. The privacy and terms pages already use it, but the app still says "Mock Interviewer". The owner approved the rename on 2026-11-05 for the same release as AMI-64.

## Acceptance Criteria

- [ ] **Frontend:**
  - the sidebar product name (`+layout.svelte`) and the pre-join header (`PreJoin.svelte`) read **AMI**, with the letter mark "A" instead of "M";
  - the home page title is "AMI";
  - every other page's `<title>` follows the privacy pages' pattern, "{Page} · AMI", for example "Interviews · AMI" and "Sign in · AMI". The room keeps a plain "Interview room · AMI";
  - no "Mock Interviewer" remains in `src/` (a test or grep check);
  - the existing layout and style are unchanged.
- [ ] **Backend:** the FastAPI `title` in `app/main.py` and the dev room's heading say "AMI".
- [ ] **Unchanged:** the interviewer personas (Maya and the others) and every doc, ticket and log.
- [ ] Tests updated, gates clean, no commits.

## Not in this ticket

The Supabase auth emails (invite, reset). Their subject and sender name are set in the Supabase dashboard, and the owner updates them along with the SMTP setup.
