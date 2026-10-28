# Redesign: approved prototype (2026-10-25)

The owner approved this prototype on 2026-10-25. It replaces the green "across the table" design and the micro1/Meet room. Where this document and the prototype disagree, the prototype wins. Anything neither covers is the builder's call, recorded as one line in `DECISIONS.md`.

- **Prototype source:** `docs/design/prototype/*.dc.html`. Each file is HTML plus a small `Component` class whose `renderVals()` holds the sample data and the interaction logic. Read the markup for layout and the inline styles for exact sizes, colours and spacing. The files need the canvas runtime to render. The owner can view them at the private artifact link; agents read the source.
- **Board map:** `canvas.json`. Row 1 holds the interview: Before you start, the room, the phone room, and stills of the three room states. Row 2 holds the app: Interviews, Edit interview, Report, Questions, Rubrics. Row 3 holds the dark variants.

## Owner rules (standing)

- Simple, clean layout with high contrast.
- No colour gradients, no purple, no neon blobs, no random drop shadows.
- Never use Inter, Roboto, Arial or Space Grotesk.
- No uniform stacked cards, and no rounded 1px-border card around every section. Separate content with type size, hierarchy, whitespace and hairline rules.
- References: **Linear** for the app pages. **Google Meet is a structural reference only.** The room must not look like a Meet copy, so none of these: Google blue or grey, the letter-avatar tile, the red hang-up pill.

## Tokens

| Token | Light | Dark |
|---|---|---|
| bg | `#FFFFFF` | `#0F1012` |
| sidebar | `#FAFAFA` | `#0B0C0D` |
| ink | `#0F1012` | `#EDEEF0` |
| secondary text | `#5C5F66` | `#A3A6AD` |
| tertiary text | `#6B6F76` | `#8B8F97` |
| hairline | `#E8E8EB` | `#24262A` |
| hover | `#F2F2F4` | `#1A1B1E` |
| field border | `#D9DADE` | `#2C2E33` |
| accent (buttons) | `#2563EB` on `#FFFFFF` | `#5B93FF` on `#0B0C0D` |
| accent text | `#1D4ED8` | `#7AA7FF` |
| pill | `#F0F0F2`, hover `#E4E4E8` | `#1F2023`, hover `#2A2C30` |
| pill selected | `#E3ECFD` / `#1D4ED8` | `#1B2A45` / `#A8C5FF` |
| danger | `#B91C1C` | `#F87171` |

- **The room is always dark.**
  - Page `#0F1012`, surfaces `#17181B` / `#1F2023`, controls `#1F2023` with hover `#2A2C30`.
  - Accent `#5B93FF`.
  - Off state for mic or camera: `#E5484D` fill with a white icon.
- **Font:** Geist, from Google Fonts.
  - Numbers use the body font with `font-variant-numeric: tabular-nums`, never a mono font. The owner disliked the slashed zero.
  - Geist Mono is not used.
- **Radii:**
  - buttons and inputs 8px;
  - tag pills and filter pills 999px;
  - camera tiles 14px desktop, 12px phone;
  - small status labels such as "Starter" 4px.
- **Motion:**
  - Ease-out `cubic-bezier(.23,1,.32,1)`.
  - Fades are 180ms on opacity plus 240ms on transform, with a 4px rise.
  - Everything respects `prefers-reduced-motion`.

## App shell (every app page)

- **Sidebar**, 232px wide, `sidebar` background, hairline on the right.
  - Logo mark "M" plus "Mock Interviewer".
  - Navigation: **Interviews · Questions · Rubrics · Analysis**. History is renamed Analysis and opens the latest report and progress.
  - The user's name at the bottom.
- **Content column:** max 880px wide (Report 820px, Rubrics 1000px), centred, padding 40px.
- **Page header:** a 22px/600 title, a 14px secondary description, and primary actions on the right.

## Pages

### Interviews (`Interviews.dc.html`)

- **Filter row:** one row of round pills with counts: All · Yours · Starter · then every tag sorted by count. One pill is selected at a time.
  - The search box sits on the right. It is top-aligned with the first row of pills and has the same 28px height.
  - Extra pills wrap underneath on the left.
- **Table** with columns Interview | Questions | Attempts | Best score | chevron.
  - Numbers are centred under their headers, in tabular figures.
  - Best score is 600 weight. "–" (no score yet) uses tertiary text.
- **Each row:**
  - The title. The whole row is the link, using the stretched-link pattern.
  - A "Starter" label if it's a starter interview.
  - The tags as round pills, then the persona name in tertiary text.
  - **Clicking a tag pill filters the page by that tag.** It selects the same pill in the filter row; clicking it again returns to All. The pills are real buttons sitting above the row link.
- **Empty filter:** "No interviews here are tagged X."
- **Recent sessions** below the table.

### Questions (`Questions.dc.html`)

- **Header:** Import JSON, plus **New question**, which opens an inline composer with question, key points and tags.
- **Filter row:** the same pill pattern as Interviews: All · Starter · tags with counts. Search on the right.
- **Rows:** the question text as the expand toggle, then the Starter label and tag pills underneath. Clicking a tag pill filters the page. On the right, "In N interviews" (needs a usage count, see AMI-43).
- **Expanded row:** the key points, then actions:
  - Edit (own questions only);
  - Duplicate, or "Duplicate to edit" for starters;
  - Add to an interview;
  - Delete (own questions only).
- **Composer tags:** token pills with ✕, plus an "Add a tag" input.

### Rubrics (`Rubrics.dc.html`)

- **Layout:** a list on the left, 240px wide. Each entry shows the name, a Starter label, and "N criteria · N interviews". The editor is on the right.
- **Editor header:** the name as a borderless 26px input, then "Used by …" listing the interviews that use this rubric.
- **Each criterion:**
  - a name input and a "what a 5 looks like" textarea;
  - a weight from 1 to 5, set with − and +;
  - "Share of score": the weight's percentage of the total, with a thin bar;
  - remove ✕, shown on hover or focus.
- **Below the criteria:** Add criterion, then "How the score is worked out". This explains the weighted average and works an example from the current weights. The backend already does the scoring; the example is display only.
- **Starter rubric:** read-only, with "Duplicate to edit".
- **Bottom:** Save rubric, Discard changes, and Delete rubric (danger, right-aligned).

### Edit interview (`Editor.dc.html`)

- **Header:** a breadcrumb, a borderless title, the rubric select, and tags as token pills.
- **Persona:** a textarea with a character count.
- **Questions:** an ordered list with drag handle, number, text and tag pills. Each tag pill links to `/questions?tag=…`.
- **Adding questions:**
  - "Add from library" lists library questions not yet in this interview, with tag pills and an Add action.
  - "Add a new question" opens an inline composer, which also saves to the library.

### Report (`Report.dc.html`)

The page runs top to bottom:

1. **Header:** the score with its change since the last attempt, and a one-line verdict.
2. **Areas to improve:** numbered, up to 3. Each one shows:
   - the title;
   - the questions it was seen in;
   - a status: "New this attempt", "Last time's advice, partly taken up", or "Improved since last time";
   - why it matters;
   - "You said" with a verbatim quote;
   - "How to improve" as steps;
   - "A stronger version".
3. **What went well**, then **Say more of · say less of**.
4. **Scores:** each criterion with its weight share, score bar, change, and a one-line note.
5. **How you sounded:** pace, filler words per 100, average answer length, time to first word, follow-ups needed. Each has a value and a judgement in words.
6. **Question by question:** expandable rows showing:
   - the score and a one-line note;
   - the transcript;
   - length and pace;
   - the follow-up that was asked;
   - covered ✓ and missed –;
   - each criterion with its reason and score;
   - a stronger answer, and what to avoid.
7. **Your progress on this interview:** the existing AMI-41 chart.
8. **Practise next:** 3 questions, each with the reason it targets an area to improve.

The data each section needs, and which parts are new, is listed in `tickets/AMI-43.md`.

### Before you start (`Prejoin.dc.html`)

This replaces Meet's "Ready to join?". It has light and dark versions.

- **Left side:**
  - "General interview" above the heading **Check your mic and camera**.
  - One line on what to expect: persona, number of questions, about how long, spoken feedback at the end.
  - Device rows: Microphone (select and live level meter), Camera (select), Speaker (select and "Play a test sound").
  - The headphones note.
  - **Start interview** (primary, 8px radius) and **Back**.
- **Right side:**
  - A 480×360 camera preview with mic and camera buttons under it.
  - "Your camera stays on your screen. Nothing is recorded or sent."
  - It sits in the same place as the self-view in the room.

### Interview room (`RoomB.dc.html`; phone `RoomPhone.dc.html`)

Layout **"question first"**. This replaces the Meet/micro1 room and the Orb.

- **Header** (64px, hairline under it):
  - left: the interview title;
  - right: the timer in tabular figures, then **End interview** as a danger text button (it confirms, then ends the session).
  - **No question progress.** No progress marks and no "Question n of 4".
- **Left, the main column** (max 760px, 96px from the left edge, vertically centred):
  - **The current question** at 34px/1.3, weight 500, tracking −0.015em.
  - Under it, **Maya's line**:
    - a 36px avatar (tinted accent circle with an initial);
    - **"Maya · speaking"** (name, a 4px dot, then the state word);
    - her **voice bars**: 14 bars, 3px wide, 28px tall.
  - Under that, a hint that appears only while listening: "Maya replies when you stop speaking." Its space is always reserved so nothing shifts.
- **Right:**
  - the self-view, 360×270, labelled "You". It shows your mic level while you speak and "Mic off" when muted;
  - under it, the mic and camera buttons (44px circles).
- **States:**
  - **speaking:** the bars animate in accent.
  - **listening:** the bars go low and grey. The hint and your mic level fade in.
  - **thinking:** the bars pulse left to right in light grey.
  - The bars never stop and restart between states. Only their amplitude and colour change.
  - The state word fades over: 170ms out, swap, then in.
- **The question shown** is the latest interviewer line whose `say` kind is `question`, `follow_up` or `clarify`.
  - **A follow-up is a new question.** It replaces the text with the same fade. It is never shown as a sub-label or appended under the main question.
  - Nudges never replace the question.
  - Before question 1 the opening line takes that place. This is the builder's call; record it.
- **Removed from the app, not just from the prototype:**
  - the **Done answering** button. It was a Manager addition from micro1, and the owner rejected it;
  - the **"Recording…" pill**. The app does not record;
  - **captions** and the CC toggle;
  - the Orb.
- **Phone:**
  - header with the title, the timer and **End**;
  - the question at 26px at the top, with Maya's line and the hint under it;
  - at the bottom, the mic and camera buttons (52px) on the left and a 120×160 portrait self-view on the right.
- **The prototype's light "PROTOTYPE" playback strip** is a demo tool and is not built.
