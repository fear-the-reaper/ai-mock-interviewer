Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md

# AMI-17: `/banks`, `/rubrics`, `/interviews/new` pages + Supabase auth (5 pts, blocked by: AMI-02, AMI-16)

**Agent:** frontend-developer · **Wave:** 8 · **Owns:** `frontend/` only.

## Summary

Add the pre-interview flow: an email/password sign-in page, bank and rubric management pages (list, upload a JSON file validated client-side with the same rules as the backend, delete), and `/interviews/new` where the candidate picks a bank and a rubric, optionally edits criterion names, descriptions and weights inline, and starts the interview. The edits are sent as `rubric_edits` on `POST /api/interviews`; the backend snapshots them onto the interview row. On success the page navigates to the room.

## REST (pinned; prefix `/api`, Bearer JWT)

`GET/POST /banks`, `DELETE /banks/{id}`, `GET/POST /rubrics`, `DELETE /rubrics/{id}`, `POST /interviews {bank_id, rubric_id, rubric_edits?}` → `{id}`. List rows have shape `{id, data, created_at}` where `data` is the validated JSON. `POST /banks` and `POST /rubrics` take `{data}`.

## Implementation Steps

1. **Client-side validators** — `frontend/src/lib/validate.ts` (mirror the backend rules: unique ids, ≥1 question / ≥1 criterion, weights > 0, required strings)
   ```ts
   export interface Question { id: string; text: string; key_points: string[] }
   export interface Bank { title: string; greeting: string; closing: string; questions: Question[] }
   export interface Criterion { id: string; name: string; weight: number; description: string }
   export interface Rubric { title: string; criteria: Criterion[] }

   const isStr = (v: unknown): v is string => typeof v === 'string' && v.trim().length > 0;

   function uniqueIds(items: { id: unknown }[]): string[] {
     const seen = new Set<string>(), errs: string[] = [];
     items.forEach((it, i) => {
       if (!isStr(it.id)) errs.push(`item ${i}: id is required`);
       else if (seen.has(it.id)) errs.push(`duplicate id "${it.id}"`);
       else seen.add(it.id);
     });
     return errs;
   }

   export function validateBank(v: unknown): string[] {
     const errs: string[] = [];
     const b = v as Partial<Bank>;
     if (!b || typeof b !== 'object') return ['bank must be an object'];
     for (const k of ['title', 'greeting', 'closing'] as const) if (!isStr(b[k])) errs.push(`${k} is required`);
     if (!Array.isArray(b.questions) || b.questions.length === 0) return [...errs, 'at least one question is required'];
     errs.push(...uniqueIds(b.questions));
     b.questions.forEach((q, i) => {
       if (!isStr(q.text)) errs.push(`question ${i}: text is required`);
       if (!Array.isArray(q.key_points) || !q.key_points.every(isStr)) errs.push(`question ${i}: key_points must be non-empty strings`);
     });
     return errs;
   }

   export function validateRubric(v: unknown): string[] {
     const errs: string[] = [];
     const r = v as Partial<Rubric>;
     if (!r || typeof r !== 'object') return ['rubric must be an object'];
     if (!isStr(r.title)) errs.push('title is required');
     if (!Array.isArray(r.criteria) || r.criteria.length === 0) return [...errs, 'at least one criterion is required'];
     errs.push(...uniqueIds(r.criteria));
     r.criteria.forEach((c, i) => {
       if (!isStr(c.name)) errs.push(`criterion ${i}: name is required`);
       if (!isStr(c.description)) errs.push(`criterion ${i}: description is required`);
       if (typeof c.weight !== 'number' || !(c.weight > 0)) errs.push(`criterion ${i}: weight must be above 0`);
     });
     return errs;
   }

   export function parseJsonFile(text: string): { value: unknown; error?: string } {
     try { return { value: JSON.parse(text) }; } catch (e) { return { value: null, error: `invalid JSON: ${(e as Error).message}` }; }
   }
   ```

2. **Rubric edit reducer** — `frontend/src/lib/rubric-edit.ts`
   - Edits are applied to a copy of the chosen rubric in the UI; on Start, `diffRubric(original, edited)` turns the difference into the backend's `rubric_edits` shape from AMI-16: `[{id, name?, description?, weight?}]`, one entry per changed criterion with only the changed fields. Ids and the set of criteria cannot change. (DECISIONS.md: "`rubric_edits` is a per-criterion diff list, applied and validated by the backend.")
   ```ts
   export type CriterionEdit = { id: string; name?: string; description?: string; weight?: number };
   export function diffRubric(original: Rubric, edited: Rubric): CriterionEdit[] {
     const out: CriterionEdit[] = [];
     for (const c of edited.criteria) {
       const o = original.criteria.find((x) => x.id === c.id);
       if (!o) continue;
       const e: CriterionEdit = { id: c.id };
       if (c.name !== o.name) e.name = c.name;
       if (c.description !== o.description) e.description = c.description;
       if (c.weight !== o.weight) e.weight = c.weight;
       if (Object.keys(e).length > 1) out.push(e);
     }
     return out;
   }
   ```
   ```ts
   import type { Rubric } from './validate';
   export type RubricEdit =
     | { type: 'name'; id: string; value: string }
     | { type: 'description'; id: string; value: string }
     | { type: 'weight'; id: string; value: number }
     | { type: 'reset'; rubric: Rubric };

   export function reduceRubric(r: Rubric, e: RubricEdit): Rubric {
     if (e.type === 'reset') return structuredClone(e.rubric);
     return {
       ...r,
       criteria: r.criteria.map((c) => {
         if (c.id !== e.id) return c;
         if (e.type === 'name') return { ...c, name: e.value };
         if (e.type === 'description') return { ...c, description: e.value };
         return { ...c, weight: e.value };
       })
     };
   }

   export function normalisedWeights(r: Rubric): Record<string, number> {
     const total = r.criteria.reduce((a, c) => a + c.weight, 0);
     return Object.fromEntries(r.criteria.map((c) => [c.id, total > 0 ? c.weight / total : 0]));
   }

   export function isEdited(a: Rubric, b: Rubric): boolean {
     return JSON.stringify(a) !== JSON.stringify(b);
   }
   ```

3. **Login page** — `frontend/src/routes/login/+page.svelte`
   - Email + password form with "Sign in" and "Sign up" buttons calling `supabase().auth.signInWithPassword` / `signUp`; on success `goto($page.url.searchParams.get('next') ?? '/interviews/new')`. Show the Supabase error message inline. `data-testid`: `email`, `password`, `sign-in`, `sign-up`, `auth-error`.

4. **Auth guard** — `frontend/src/lib/guard.ts`
   ```ts
   import { goto } from '$app/navigation';
   import { accessToken } from './supabase';
   export async function requireAuth(next: string): Promise<boolean> {
     if (await accessToken()) return true;
     await goto(`/login?next=${encodeURIComponent(next)}`);
     return false;
   }
   ```
   Call it in `onMount` of every page below and in the room (AMI-13 already redirects on Start).

5. **Banks and rubrics pages** — `frontend/src/routes/banks/+page.svelte`, `frontend/src/routes/rubrics/+page.svelte`
   - Both share `frontend/src/lib/components/JsonList.svelte` with props `kind: 'banks' | 'rubrics'`, `validate`, and `label` (the `data.title` to display). It: loads `api.get(\`/${kind}\`)`; has a file input (`accept=".json"`), reads the file, `parseJsonFile` + `validate`, shows the error list (`data-testid="validation-errors"`) or POSTs `{data}` and reloads the list; each row shows title, question/criterion count, created date and a Delete button (confirm dialog) → `api.del(\`/${kind}/${id}\`)`.
   - `data-testid`s: `upload-input`, `item-row`, `delete-button`.

6. **New interview page** — `frontend/src/routes/interviews/new/+page.svelte`
   - Loads banks and rubrics in parallel; two `<select>`s (`data-testid="bank-select"`, `rubric-select`); when a rubric is chosen, `edited = structuredClone(rubric.data)` and an editor table renders one row per criterion: name `<input>`, description `<textarea>`, weight `<input type=number min=0.1 step=0.1>`, plus a computed "share" column from `normalisedWeights` and a Reset button. Weight inputs that are empty or ≤ 0 disable Start and show "weight must be above 0".
   - **Start interview** (`data-testid="start-interview"`) → `api.post<{id}>('/interviews', { bank_id, rubric_id, rubric_edits: diffRubric(original, edited) })` → `goto(\`/interviews/${id}/room\`)`. Show `ApiError.detail` on failure (`data-testid="form-error"`).
   - Empty states link to `/banks` or `/rubrics` when the user has none.

## Files to Modify

| File | Action | Description |
|------|--------|-------------|
| `frontend/src/lib/validate.ts` | Create | `validateBank`, `validateRubric`, `parseJsonFile`, types |
| `frontend/src/lib/rubric-edit.ts` | Create | `reduceRubric`, `normalisedWeights`, `isEdited` |
| `frontend/src/lib/guard.ts` | Create | `requireAuth` |
| `frontend/src/lib/components/JsonList.svelte` | Create | Shared list/upload/delete UI |
| `frontend/src/routes/login/+page.svelte` | Create | Email/password sign in / sign up |
| `frontend/src/routes/banks/+page.svelte` | Create | Uses `JsonList` with `validateBank` |
| `frontend/src/routes/rubrics/+page.svelte` | Create | Uses `JsonList` with `validateRubric` |
| `frontend/src/routes/interviews/new/+page.svelte` | Create | Pick bank + rubric, edit rubric, start |

## Tests

### File: `frontend/src/lib/validate.test.ts`

```ts
import { describe, test, expect } from 'vitest';
import { validateBank, validateRubric, parseJsonFile } from './validate';

const bank = {
  title: 'Backend', greeting: 'Hi', closing: 'Bye',
  questions: [{ id: 'q1', text: 'Design a rate limiter?', key_points: ['token bucket'] }]
};
const rubric = {
  title: 'Mid', criteria: [{ id: 'depth', name: 'Depth', weight: 2, description: 'Specific' }]
};

describe('validateBank', () => {
  test('accepts a valid bank', () => expect(validateBank(bank)).toEqual([]));
  test('requires at least one question', () =>
    expect(validateBank({ ...bank, questions: [] })).toContain('at least one question is required'));
  test('rejects duplicate ids', () =>
    expect(validateBank({ ...bank, questions: [bank.questions[0], bank.questions[0]] })).toContain('duplicate id "q1"'));
  test('requires title, greeting, closing', () => {
    const errs = validateBank({ questions: bank.questions });
    expect(errs).toEqual(expect.arrayContaining(['title is required', 'greeting is required', 'closing is required']));
  });
  test('rejects non-string key points', () =>
    expect(validateBank({ ...bank, questions: [{ id: 'a', text: 't', key_points: [1] }] })[0]).toMatch(/key_points/));
  test('rejects non-objects', () => expect(validateBank('x')).toEqual(['bank must be an object']));
});

describe('validateRubric', () => {
  test('accepts a valid rubric', () => expect(validateRubric(rubric)).toEqual([]));
  test('requires at least one criterion', () =>
    expect(validateRubric({ title: 't', criteria: [] })).toContain('at least one criterion is required'));
  test('weights must be above 0', () => {
    for (const w of [0, -1, '2', undefined]) {
      const errs = validateRubric({ ...rubric, criteria: [{ ...rubric.criteria[0], weight: w }] });
      expect(errs.some((e) => e.includes('weight must be above 0'))).toBe(true);
    }
  });
  test('rejects duplicate ids', () =>
    expect(validateRubric({ ...rubric, criteria: [rubric.criteria[0], rubric.criteria[0]] })).toContain('duplicate id "depth"'));
});

describe('parseJsonFile', () => {
  test('parses valid JSON', () => expect(parseJsonFile('{"a":1}')).toEqual({ value: { a: 1 } }));
  test('reports invalid JSON', () => expect(parseJsonFile('{').error).toMatch(/invalid JSON/));
});
```

### File: `frontend/src/lib/rubric-edit.test.ts`

```ts
import { describe, test, expect } from 'vitest';
import { reduceRubric, normalisedWeights, isEdited } from './rubric-edit';
import type { Rubric } from './validate';

const base: Rubric = {
  title: 'Mid',
  criteria: [
    { id: 'depth', name: 'Depth', weight: 2, description: 'd' },
    { id: 'tradeoffs', name: 'Trade-offs', weight: 1, description: 't' },
    { id: 'clarity', name: 'Clarity', weight: 1, description: 'c' }
  ]
};

describe('reduceRubric', () => {
  test('edits only the targeted criterion', () => {
    const r = reduceRubric(base, { type: 'name', id: 'depth', value: 'Technical depth' });
    expect(r.criteria[0].name).toBe('Technical depth');
    expect(r.criteria[1]).toEqual(base.criteria[1]);
    expect(base.criteria[0].name).toBe('Depth'); // no mutation
  });
  test('edits description and weight', () => {
    let r = reduceRubric(base, { type: 'description', id: 'clarity', value: 'Clear out loud' });
    r = reduceRubric(r, { type: 'weight', id: 'clarity', value: 3 });
    expect(r.criteria[2]).toMatchObject({ description: 'Clear out loud', weight: 3 });
  });
  test('reset restores the original', () => {
    const r = reduceRubric(reduceRubric(base, { type: 'weight', id: 'depth', value: 9 }), { type: 'reset', rubric: base });
    expect(r).toEqual(base);
    expect(r).not.toBe(base);
  });
});

describe('normalisedWeights', () => {
  test('2,1,1 → 50/25/25', () => {
    expect(normalisedWeights(base)).toEqual({ depth: 0.5, tradeoffs: 0.25, clarity: 0.25 });
  });
  test('all zero → all zero (no NaN)', () => {
    const z = { ...base, criteria: base.criteria.map((c) => ({ ...c, weight: 0 })) };
    expect(Object.values(normalisedWeights(z))).toEqual([0, 0, 0]);
  });
});

describe('isEdited', () => {
  test('false for a clone, true after an edit', () => {
    expect(isEdited(base, structuredClone(base))).toBe(false);
    expect(isEdited(base, reduceRubric(base, { type: 'weight', id: 'depth', value: 1 }))).toBe(true);
  });
});
```

### File: `frontend/src/routes/interviews/new/new.test.ts` (component smoke test)

```ts
import { describe, test, expect, vi } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/svelte';

const post = vi.fn(async () => ({ id: 'iv-42' }));
const get = vi.fn(async (path: string) =>
  path === '/banks'
    ? [{ id: 'b1', data: { title: 'Backend', greeting: 'g', closing: 'c', questions: [{ id: 'q', text: 't', key_points: [] }] }, created_at: '' }]
    : [{ id: 'r1', data: { title: 'Mid', criteria: [{ id: 'depth', name: 'Depth', weight: 2, description: 'd' }] }, created_at: '' }]
);
vi.mock('$lib/api', () => ({ api: { get, post }, ApiError: class extends Error {} }));
vi.mock('$lib/guard', () => ({ requireAuth: async () => true }));
const goto = vi.fn();
vi.mock('$app/navigation', () => ({ goto }));

import Page from './+page.svelte';

describe('/interviews/new', () => {
  test('starts an interview with edited rubric and navigates to the room', async () => {
    render(Page);
    await waitFor(() => expect(screen.getByTestId('bank-select')).toBeTruthy());
    await fireEvent.change(screen.getByTestId('bank-select'), { target: { value: 'b1' } });
    await fireEvent.change(screen.getByTestId('rubric-select'), { target: { value: 'r1' } });
    const weight = await screen.findByTestId('weight-depth');
    await fireEvent.input(weight, { target: { value: '3' } });
    await fireEvent.click(screen.getByTestId('start-interview'));
    await waitFor(() => expect(post).toHaveBeenCalled());
    const [path, body] = post.mock.calls[0] as unknown as [string, { bank_id: string; rubric_id: string; rubric_edits: { id: string; weight?: number }[] }];
    expect(path).toBe('/interviews');
    expect(body.bank_id).toBe('b1');
    expect(body.rubric_id).toBe('r1');
    expect(body.rubric_edits).toEqual([{ id: 'depth', weight: 3 }]);
    expect(goto).toHaveBeenCalledWith('/interviews/iv-42/room');
  });
});
```
(The weight input must carry `data-testid={"weight-" + c.id}`.)

## Acceptance Criteria

- [ ] Signed-out users hitting `/banks`, `/rubrics`, `/interviews/new` are sent to `/login?next=…` and return after sign-in
- [ ] Uploading an invalid JSON file shows the validation errors and sends nothing
- [ ] Uploading a valid file POSTs `{data}` and the list refreshes; Delete removes the row
- [ ] `/interviews/new` lets the user edit names, descriptions and weights; shares update live; weight ≤ 0 blocks Start
- [ ] `POST /api/interviews` carries `rubric_edits` as a diff list (empty when unchanged), and the page navigates to `/interviews/{id}/room`
- [ ] DECISIONS.md entry: `rubric_edits` is a per-criterion diff list (`[{id, name?, description?, weight?}]`)
- [ ] All tests passing
- [ ] No TypeScript errors (`npm run check`)
- [ ] Linting passes (`npm run lint`)
