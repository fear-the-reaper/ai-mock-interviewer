Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md
Owner: Frontend
Design: docs/design/redesign.md (Linear-like app pages; no uniform cards, hierarchy and whitespace)

# AMI-66: The IMG Residency Template page (3 pts)

## Why

On the live site the owner clicked the "IMG Residency Template" heading on the Interviews page and nothing happened. It's a plain heading, but it sits in the list like a row, so it looks clickable. The owner chose (2026-11-06) to give the template its own page.

## Acceptance Criteria

- [ ] **A new page, `/templates/img-residency`.**
  - The `<title>` is "IMG Residency Template · AMI".
  - A breadcrumb reads "Interviews / IMG Residency Template".
  - **The header:**
    - the title "IMG Residency Template";
    - the line "A full IMG interview day: program director, residents, faculty and chair";
    - one plain sentence: "Practise each interview of a residency interview day. Do them in order, or start with the one you need most.";
    - **progress**, for example "2 of 4 practised", from each interview's `attempts`.
  - **The four interviews, in type order** (PD → resident → faculty → chair, as on the Interviews page). Each is a section separated by whitespace and a divider, not a card, and has:
    - a step number and the label ("1 · PD interview");
    - the interview's title, and the interviewer: the persona's first sentence;
    - its questions, numbered;
    - attempts and best score ("Not practised yet" when there are none);
    - a **Start** button that starts a session exactly as the interview page's Start session does, reusing that code, and an "Open" link to the interview page;
    - the collapsed "Questions you could ask the {program director | residents | faculty | chair}" list, reusing `AskQuestions`.
  - **Data:** `GET /api/interviews?tag=img-residency-template` for the four, plus their details for the questions. If either call fails, show the existing error state and log it in the client log.
- [ ] **The Interviews page:** the template group's heading becomes a link to the page, with a "View template" affordance (for example a chevron, like the rows) and a hover state. The four rows stay below it as they are.
- [ ] **A template interview's own page** (`/interviews/[id]` for an interview tagged `img-residency-template`): the breadcrumb becomes "Interviews / IMG Residency Template / {title}", with a link back to the template page.
- [ ] **Style:** the existing type and palette, works at 390 px with no sideways scroll, and no new colours or components beyond what's needed.
- [ ] **Tests:**
  - the page renders the four in order, with their questions, progress and personas;
  - Start calls the same start-session code;
  - the ask lists use the right `who`;
  - the error state;
  - the Interviews heading links to the page;
  - the breadcrumb on a template interview;
  - the layout at 390 px.
- [ ] No backend change: everything comes from existing endpoints. If something is missing, say so. No Gemini calls, no credentials, no commits; check, lint and the tests clean.
- [ ] Screenshots: the page (desktop, phone), the Interviews page heading with its hover state, and a template interview's breadcrumb.

## Later (not this ticket)

"Start the interview day": run all four back to back with one combined report. The owner may ask for it after trying this page.
