Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md

# AMI-18: Report page (3 pts, blocked by: AMI-02, AMI-16)

**Agent:** frontend-developer · **Wave:** 8 · **Owns:** `frontend/` only.

## Summary

Implement `/interviews/[id]/report` exactly as the overview's "Report page" (step 11): the overall score out of 5, a bar per rubric criterion, one card per question with its score, transcript, covered and missed key points and say / don't-say lists, the delivery metrics, and the improvements list. It loads `GET /api/interviews/{id}/report`, polls while the backend is still analysing, flags `ungraded` questions as a system error, and shows a cancellation variant when the interview status is `CANCELLED`.

## Report shape (pinned from Shared Contracts)

```ts
export interface Report {
  interview_id: string;
  overall_score: number | null;
  criteria: Record<string, number>;           // per-criterion averages, keyed by criterion id
  questions: QuestionResult[];
  analysis: AnalysisOutput;
  prompt_version: string;
}
export interface QuestionResult {
  position: number; question_id: string; asked_text: string; followups: string[];
  result: GradeOutput | null; score: number | null; metrics: DeliveryMetrics | null;
  status: 'graded' | 'no_answer' | 'ungraded'; prompt_version: string | null;
}
export interface GradeOutput {
  transcript: string;
  criteria: { id: string; score: number; evidence: string[]; reason: string }[];
  covered_points: string[]; missed_points: string[]; should_have_said: string[]; avoid_saying: string[];
}
export interface DeliveryMetrics {
  answer_seconds: number; words: number; words_per_minute: number;
  time_to_first_word_s: number; fillers_per_100_words: number; followups_needed: number;
}
export interface AnalysisOutput {
  summary: string; strengths: string[];
  improvements: { text: string; how_to_fix: string; question_ids: string[] }[];
  say_more: string[]; avoid_saying: string[];
}
```
`GET /api/interviews/{id}` returns the row with `status` and `rubric_snapshot` (criterion names for the bars). `GET /api/interviews/{id}/report` returns 404 until the report exists.

## Implementation Steps

1. **Types** — `frontend/src/lib/report-types.ts`: the interfaces above.

2. **Loader** — `frontend/src/lib/report.ts`
   ```ts
   import { api, ApiError } from './api';
   import type { Report } from './report-types';

   export interface InterviewRow {
     id: string; status: 'IN_PROGRESS' | 'ANALYZING' | 'COMPLETE' | 'CANCELLED' | 'ABORTED' | 'FAILED';
     rubric_snapshot: { criteria: { id: string; name: string; weight: number }[] };
     bank_snapshot: { title: string };
   }

   export type ReportLoad =
     | { kind: 'pending'; status: InterviewRow['status'] }
     | { kind: 'ready'; interview: InterviewRow; report: Report }
     | { kind: 'none'; interview: InterviewRow };

   export async function loadReport(id: string): Promise<ReportLoad> {
     const interview = await api.get<InterviewRow>(`/interviews/${id}`);
     try {
       const report = await api.get<Report>(`/interviews/${id}/report`);
       return { kind: 'ready', interview, report };
     } catch (e) {
       if (e instanceof ApiError && e.status === 404) {
         if (interview.status === 'IN_PROGRESS' || interview.status === 'ANALYZING') return { kind: 'pending', status: interview.status };
         return { kind: 'none', interview };
       }
       throw e;
     }
   }

   export function criterionName(interview: InterviewRow, id: string): string {
     return interview.rubric_snapshot.criteria.find((c) => c.id === id)?.name ?? id;
   }

   export function fmtScore(n: number | null | undefined): string {
     return n === null || n === undefined ? '–' : n.toFixed(1);
   }
   ```

3. **Components** — `frontend/src/lib/components/`
   - `ScoreBar.svelte` props `name`, `score` (1–5 or null): a labelled bar whose width is `((score - 1) / 4) * 100%`, with `aria-valuenow`; renders "ungraded" when null.
   - `QuestionCard.svelte` props `q: QuestionResult`, `data-testid="question-card"`: header "Q{position} · {fmtScore(score)}/5" + `asked_text`; follow-ups listed under it; if `status === 'ungraded'` show a `data-testid="ungraded-flag"` note "Grading failed (system error); not counted in averages"; if `no_answer` show "No answer; scored 1 on every criterion"; otherwise: transcript (`<blockquote>`), per-criterion mini scores with the `reason`, "Covered" and "Missed" key point lists, "Say more like" (`should_have_said`), "Avoid saying" (`avoid_saying`), and a metrics line `{answer_seconds}s · {words_per_minute} wpm · {fillers_per_100_words} fillers/100 words · first word at {time_to_first_word_s}s · {followups_needed} follow-ups`.
   - `Improvements.svelte` props `analysis`: strengths list, improvements list with `how_to_fix` and "see Q…" chips from `question_ids`, then `say_more` and `avoid_saying`.

4. **Page** — `frontend/src/routes/interviews/[id]/report/+page.svelte`
   - `onMount`: `requireAuth`, then `loadReport`; if `pending`, poll every 3 s (`ANALYZING` shows "Putting your feedback together…", `data-testid="report-pending"`) until ready or `none`.
   - Ready: title from `bank_snapshot.title`; if `interview.status === 'CANCELLED'` a top banner `data-testid="cancelled-banner"`: "This interview was cancelled after two minutes of silence. Scores below cover the questions that were answered."; then `<h2 data-testid="overall-score">{fmtScore(report.overall_score)} / 5</h2>`, one `ScoreBar` per `interview.rubric_snapshot.criteria` (score from `report.criteria[id]`), `analysis.summary`, the cards (sorted by `position`), delivery metrics summary (averages across graded questions), and `Improvements`.
   - `none` (ABORTED/FAILED with no report): "No report is available for this interview." with a link to `/interviews/new`.

5. **Styling**: plain CSS in each component; bars use a neutral fill, cards a 1 px border; nothing fancy, but readable on a phone (max-width 720 px, 16 px gutter).

## Files to Modify

| File | Action | Description |
|------|--------|-------------|
| `frontend/src/lib/report-types.ts` | Create | Report / QuestionResult / GradeOutput / DeliveryMetrics / AnalysisOutput |
| `frontend/src/lib/report.ts` | Create | `loadReport`, `criterionName`, `fmtScore` |
| `frontend/src/lib/components/ScoreBar.svelte` | Create | Criterion bar |
| `frontend/src/lib/components/QuestionCard.svelte` | Create | Per-question card |
| `frontend/src/lib/components/Improvements.svelte` | Create | Analysis text sections |
| `frontend/src/routes/interviews/[id]/report/+page.svelte` | Create | Page with pending/ready/none/cancelled states |
| `frontend/src/lib/fixtures/report.json` | Create | Fixture used by tests (below) |

## Tests

### File: `frontend/src/lib/fixtures/report.json`

```json
{
  "interview": {
    "id": "iv-1",
    "status": "COMPLETE",
    "bank_snapshot": { "title": "Backend Engineer (Mid-level)" },
    "rubric_snapshot": { "criteria": [
      { "id": "depth", "name": "Technical depth", "weight": 2 },
      { "id": "tradeoffs", "name": "Trade-offs", "weight": 1 },
      { "id": "clarity", "name": "Communication", "weight": 1 }
    ] }
  },
  "report": {
    "interview_id": "iv-1",
    "overall_score": 3.25,
    "criteria": { "depth": 3.5, "tradeoffs": 3.0, "clarity": 3.0 },
    "prompt_version": "analyze-v1",
    "analysis": {
      "summary": "Solid fundamentals, thin on trade-offs.",
      "strengths": ["Names the right algorithms"],
      "improvements": [{ "text": "Discuss alternatives before choosing", "how_to_fix": "Name two options and say why one fits", "question_ids": ["rate-limiter"] }],
      "say_more": ["Return 429 with Retry-After"],
      "avoid_saying": ["In-memory counters work across servers"]
    },
    "questions": [
      {
        "position": 1, "question_id": "rate-limiter", "asked_text": "How would you design a rate limiter?",
        "followups": ["How would that work across servers?"], "status": "graded", "score": 3.5, "prompt_version": "grade-v1",
        "result": {
          "transcript": "I'd use a token bucket per API key.",
          "criteria": [{ "id": "depth", "score": 4, "evidence": ["token bucket per API key"], "reason": "Right algorithm" },
                       { "id": "tradeoffs", "score": 3, "evidence": [], "reason": "No alternatives" },
                       { "id": "clarity", "score": 3, "evidence": [], "reason": "Clear" }],
          "covered_points": ["Token bucket or sliding window"],
          "missed_points": ["Returns 429 with Retry-After"],
          "should_have_said": ["Return 429 with a Retry-After header"],
          "avoid_saying": ["Saying in-memory counters work across servers"]
        },
        "metrics": { "answer_seconds": 48, "words": 120, "words_per_minute": 150, "time_to_first_word_s": 1.2, "fillers_per_100_words": 2.5, "followups_needed": 1 }
      },
      {
        "position": 2, "question_id": "caching", "asked_text": "When would you add a cache?",
        "followups": [], "status": "ungraded", "score": null, "prompt_version": "grade-v1", "result": null, "metrics": null
      }
    ]
  }
}
```

### File: `frontend/src/lib/report.test.ts`

```ts
import { describe, test, expect, vi, beforeEach } from 'vitest';
import fixture from './fixtures/report.json';

const get = vi.fn();
class ApiError extends Error { constructor(public status: number, public detail: string) { super(detail); } }
vi.mock('./api', () => ({ api: { get }, ApiError }));

import { loadReport, criterionName, fmtScore } from './report';

beforeEach(() => get.mockReset());

describe('loadReport', () => {
  test('ready when both calls succeed', async () => {
    get.mockImplementation(async (p: string) => (p.endsWith('/report') ? fixture.report : fixture.interview));
    const r = await loadReport('iv-1');
    expect(r.kind).toBe('ready');
  });
  test('pending while analysing and the report 404s', async () => {
    get.mockImplementation(async (p: string) => {
      if (p.endsWith('/report')) throw new ApiError(404, 'not ready');
      return { ...fixture.interview, status: 'ANALYZING' };
    });
    expect(await loadReport('iv-1')).toEqual({ kind: 'pending', status: 'ANALYZING' });
  });
  test('none for an aborted interview without a report', async () => {
    get.mockImplementation(async (p: string) => {
      if (p.endsWith('/report')) throw new ApiError(404, 'none');
      return { ...fixture.interview, status: 'ABORTED' };
    });
    expect((await loadReport('iv-1')).kind).toBe('none');
  });
  test('rethrows non-404 errors', async () => {
    get.mockImplementation(async (p: string) => {
      if (p.endsWith('/report')) throw new ApiError(500, 'boom');
      return fixture.interview;
    });
    await expect(loadReport('iv-1')).rejects.toMatchObject({ status: 500 });
  });
});

test('criterionName falls back to the id', () => {
  expect(criterionName(fixture.interview as never, 'depth')).toBe('Technical depth');
  expect(criterionName(fixture.interview as never, 'zzz')).toBe('zzz');
});

test('fmtScore', () => {
  expect(fmtScore(3.25)).toBe('3.3');
  expect(fmtScore(null)).toBe('–');
});
```

### File: `frontend/src/routes/interviews/[id]/report/report.test.ts`

```ts
import { describe, test, expect, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/svelte';
import fixture from '$lib/fixtures/report.json';

vi.mock('$lib/guard', () => ({ requireAuth: async () => true }));
vi.mock('$app/stores', () => ({ page: { subscribe: (fn: (v: unknown) => void) => { fn({ params: { id: 'iv-1' } }); return () => {}; } } }));
const loadReport = vi.fn();
vi.mock('$lib/report', async (orig) => ({ ...(await orig<typeof import('$lib/report')>()), loadReport }));

import Page from './+page.svelte';

describe('report page', () => {
  test('renders overall score, bars, cards, ungraded flag and improvements', async () => {
    loadReport.mockResolvedValue({ kind: 'ready', interview: fixture.interview, report: fixture.report });
    render(Page);
    await waitFor(() => expect(screen.getByTestId('overall-score').textContent).toContain('3.3 / 5'));
    expect(screen.getAllByRole('progressbar')).toHaveLength(3);
    expect(screen.getAllByTestId('question-card')).toHaveLength(2);
    expect(screen.getByTestId('ungraded-flag')).toBeTruthy();
    expect(screen.getByText(/Token bucket or sliding window/)).toBeTruthy();
    expect(screen.getByText(/Returns 429 with Retry-After/)).toBeTruthy();
    expect(screen.getByText(/Name two options and say why one fits/)).toBeTruthy();
    expect(screen.getByText(/150 wpm/)).toBeTruthy();
    expect(screen.queryByTestId('cancelled-banner')).toBeNull();
  });

  test('shows the cancellation banner for CANCELLED interviews', async () => {
    loadReport.mockResolvedValue({ kind: 'ready', interview: { ...fixture.interview, status: 'CANCELLED' }, report: fixture.report });
    render(Page);
    await waitFor(() => expect(screen.getByTestId('cancelled-banner')).toBeTruthy());
  });

  test('shows the pending state while analysing', async () => {
    loadReport.mockResolvedValue({ kind: 'pending', status: 'ANALYZING' });
    render(Page);
    await waitFor(() => expect(screen.getByTestId('report-pending')).toBeTruthy());
  });
});
```
`ScoreBar` must render `role="progressbar"`; `tsconfig` needs `"resolveJsonModule": true` (SvelteKit's default has it).

## Acceptance Criteria

- [ ] Page shows overall score out of 5, one bar per rubric criterion (named from `rubric_snapshot`), one card per question in position order
- [ ] Cards show score, transcript, covered/missed key points, say/don't-say lists and the metrics line; `ungraded` and `no_answer` states render their flags
- [ ] Delivery metrics summary and the improvements list (with `how_to_fix`) render
- [ ] `ANALYZING` polls every 3 s and switches to the report without a reload
- [ ] `CANCELLED` shows the cancellation banner over the partial report
- [ ] Readable at 375 px width with no horizontal scroll
- [ ] All tests passing
- [ ] No TypeScript errors (`npm run check`)
- [ ] Linting passes (`npm run lint`)
