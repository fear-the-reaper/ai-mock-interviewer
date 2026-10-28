Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md

# AMI-19: Playwright e2e suite (fake mic, counter, banner, cancel, report) (5 pts, blocked by: AMI-13, AMI-14, AMI-16, AMI-17, AMI-18)

**Agent:** test-automator (QA) · **Wave:** 9 · **Owns:** `tests/e2e/` only. QA never fixes product code: file a bug report (steps, expected, actual, logs, severity) and the Manager assigns it.

## Summary

Build the headed Playwright suite the overview describes under "Browser tooling": Chromium with a fake media stream fed from a recorded answer WAV, a global setup that signs in a test user and seeds a bank and a rubric through the REST API, and specs that start an interview and assert the counter, feed an answer and assert the counter advances, assert the inactivity banner and the cancellation screen with shortened backend timers, and end an interview and assert the report page shows an overall score and per-question cards. `make e2e` runs it against `make dev`.

## Environment the backend must run with for e2e

| Variable | Value | Why |
|---|---|---|
| `INACTIVITY_WARN_S` | `5` | banner appears after 5 s of silence instead of 60 |
| `INACTIVITY_CANCEL_S` | `10` | cancellation at 10 s instead of 120 |
| `LM_FAKE` | `1` (optional) | Check/Flow/grade/analyze return canned outputs from `backend/tests/fakes/lm.py`; makes the counter/report specs deterministic and free. The Live session is always real: Gemini Live has no fake |
| `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION`, `LIVE_MODEL`, `LM_MODEL` | real | Live session |
| `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`, `SUPABASE_JWT_SECRET` | real test project | auth + persistence |

e2e-only variables (read by the Playwright config): `E2E_EMAIL`, `E2E_PASSWORD` (a Supabase user that exists in the test project; global setup signs up if sign-in fails), `E2E_BASE_URL` (default `http://localhost:5173`), `E2E_API_URL` (default `http://localhost:8000`), `PUBLIC_SUPABASE_URL`, `PUBLIC_SUPABASE_ANON_KEY`.

## Implementation Steps

1. **Package and config** — `tests/e2e/package.json`, `tests/e2e/playwright.config.ts`
   - `npm init -y && npm i -D @playwright/test @supabase/supabase-js typescript && npx playwright install chromium`
   ```ts
   import { defineConfig, devices } from '@playwright/test';
   import path from 'node:path';

   const wav = path.resolve(__dirname, 'fixtures/answer.wav');

   export default defineConfig({
     testDir: '.',
     testMatch: /.*\.spec\.ts/,
     globalSetup: './global-setup.ts',
     timeout: 180_000,
     expect: { timeout: 30_000 },
     workers: 1,                       // one Live session at a time
     retries: 0,
     reporter: [['list'], ['html', { open: 'never' }]],
     use: {
       baseURL: process.env.E2E_BASE_URL ?? 'http://localhost:5173',
       headless: false,
       storageState: 'state/auth.json',
       trace: 'retain-on-failure',
       video: 'retain-on-failure',
       launchOptions: {
         args: [
           '--use-fake-device-for-media-stream',
           '--use-fake-ui-for-media-stream',
           `--use-file-for-fake-audio-capture=${wav}`,
           '--autoplay-policy=no-user-gesture-required'
         ]
       },
       permissions: ['microphone']
     },
     projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }]
   });
   ```
   - Chromium loops the fake capture file forever by default; the file must be a 16-bit PCM WAV (mono or stereo, 44.1/48 kHz). To make the fake mic "go silent" for the inactivity spec, the spec uses the **silent** fixture via a second browser context (step 4) rather than toggling flags.

2. **Fixtures** — `tests/e2e/fixtures/answer.wav` (a recorded 20–40 s spoken answer to the sample bank's first question; any voice), `tests/e2e/fixtures/silence.wav` (5 s of zeros). Generate silence with:
   ```bash
   python3 - <<'PY'
   import wave, struct
   with wave.open('tests/e2e/fixtures/silence.wav', 'wb') as w:
       w.setnchannels(1); w.setsampwidth(2); w.setframerate(48000)
       w.writeframes(struct.pack('<h', 0) * 48000 * 5)
   PY
   ```

3. **Global setup** — `tests/e2e/global-setup.ts`: sign in (or sign up) with `@supabase/supabase-js`, write the session into localStorage via a throwaway browser page so the app's Supabase client sees it, seed one bank and one rubric through the API, and save ids to `state/seed.json`.
   ```ts
   import { chromium, type FullConfig } from '@playwright/test';
   import { createClient } from '@supabase/supabase-js';
   import fs from 'node:fs';
   import path from 'node:path';

   const bank = {
     title: 'E2E Backend', greeting: 'Hi, this is a short mock interview. Let us start.', closing: 'That is all. I will prepare your feedback now.',
     questions: [
       { id: 'rate-limiter', text: 'How would you design a rate limiter for a public API?', key_points: ['Token bucket or sliding window', 'Shared counters', 'Return 429'] },
       { id: 'caching', text: 'When would you add a cache in front of a database?', key_points: ['Read-heavy', 'Invalidation'] }
     ]
   };
   const rubric = {
     title: 'E2E rubric',
     criteria: [
       { id: 'depth', name: 'Technical depth', weight: 2, description: 'Correct and specific' },
       { id: 'clarity', name: 'Communication', weight: 1, description: 'Structured and concise' }
     ]
   };

   export default async function globalSetup(config: FullConfig) {
     const supabaseUrl = process.env.PUBLIC_SUPABASE_URL!, anon = process.env.PUBLIC_SUPABASE_ANON_KEY!;
     const email = process.env.E2E_EMAIL!, password = process.env.E2E_PASSWORD!;
     const api = process.env.E2E_API_URL ?? 'http://localhost:8000';
     const baseURL = (config.projects[0].use.baseURL as string) ?? 'http://localhost:5173';

     const sb = createClient(supabaseUrl, anon);
     let { data, error } = await sb.auth.signInWithPassword({ email, password });
     if (error) ({ data, error } = await sb.auth.signUp({ email, password }));
     if (error || !data.session) throw new Error(`e2e auth failed: ${error?.message}`);
     const token = data.session.access_token;

     const post = async (p: string, body: unknown) => {
       const r = await fetch(`${api}/api${p}`, { method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` }, body: JSON.stringify(body) });
       if (!r.ok) throw new Error(`${p}: ${r.status} ${await r.text()}`);
       return r.json();
     };
     const b = await post('/banks', { data: bank });
     const r = await post('/rubrics', { data: rubric });
     fs.mkdirSync(path.join(__dirname, 'state'), { recursive: true });
     fs.writeFileSync(path.join(__dirname, 'state/seed.json'), JSON.stringify({ bankId: b.id, rubricId: r.id, total: bank.questions.length }));

     // Put the Supabase session into the app origin's localStorage so the SPA is signed in.
     const browser = await chromium.launch();
     const page = await browser.newPage();
     await page.goto(baseURL);
     const projectRef = new URL(supabaseUrl).host.split('.')[0];
     await page.evaluate(([key, session]) => localStorage.setItem(key, session), [`sb-${projectRef}-auth-token`, JSON.stringify(data.session)]);
     await page.context().storageState({ path: path.join(__dirname, 'state/auth.json') });
     await browser.close();
   }
   ```

4. **Helpers** — `tests/e2e/helpers.ts`
   ```ts
   import { expect, type Page, type Browser } from '@playwright/test';
   import fs from 'node:fs';
   import path from 'node:path';

   export const seed = () => JSON.parse(fs.readFileSync(path.join(__dirname, 'state/seed.json'), 'utf8')) as { bankId: string; rubricId: string; total: number };

   export async function startInterview(page: Page): Promise<string> {
     const s = seed();
     await page.goto('/interviews/new');
     await page.getByTestId('bank-select').selectOption(s.bankId);
     await page.getByTestId('rubric-select').selectOption(s.rubricId);
     await page.getByTestId('start-interview').click();
     await page.waitForURL(/\/interviews\/[^/]+\/room$/);
     const id = page.url().split('/').at(-2)!;
     await expect(page.getByTestId('headphones-note')).toBeVisible();
     await page.getByTestId('start-button').click();
     return id;
   }

   export async function counter(page: Page): Promise<{ position: number; total: number }> {
     const text = await page.getByTestId('question-counter').innerText();
     const m = /Question (\d+) of (\d+)/.exec(text)!;
     return { position: Number(m[1]), total: Number(m[2]) };
   }

   /** A context whose fake mic plays silence; used by the inactivity spec. */
   export async function silentContext(browser: Browser) {
     const silence = path.resolve(__dirname, 'fixtures/silence.wav');
     const b = await browser.browserType().launch({
       headless: false,
       args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream', `--use-file-for-fake-audio-capture=${silence}`, '--autoplay-policy=no-user-gesture-required']
     });
     const ctx = await b.newContext({ storageState: path.join(__dirname, 'state/auth.json'), baseURL: process.env.E2E_BASE_URL ?? 'http://localhost:5173', permissions: ['microphone'] });
     return { ctx, close: () => b.close() };
   }
   ```

5. **Specs**

   `tests/e2e/01-start.spec.ts`
   ```ts
   import { test, expect } from '@playwright/test';
   import { startInterview, counter, seed } from './helpers';

   test('starting an interview shows Question 1 of N after the greeting', async ({ page }) => {
     await startInterview(page);
     await expect(page.getByTestId('question-counter')).toBeVisible({ timeout: 60_000 });
     expect(await counter(page)).toEqual({ position: 1, total: seed().total });
   });
   ```

   `tests/e2e/02-answer.spec.ts`
   ```ts
   import { test, expect } from '@playwright/test';
   import { startInterview, counter } from './helpers';

   test('a spoken answer from the fake mic advances the question counter', async ({ page }) => {
     await startInterview(page);
     await expect(page.getByTestId('question-counter')).toHaveText(/Question 1 of/, { timeout: 60_000 });
     // The fake mic loops answer.wav continuously; Live's VAD ends the turn on the WAV's trailing silence,
     // next_line runs Check ∥ Flow, and the server sends progress 2.
     await expect
       .poll(async () => (await counter(page)).position, { timeout: 150_000, intervals: [2000] })
       .toBeGreaterThanOrEqual(2);
   });
   ```

   `tests/e2e/03-inactivity.spec.ts` (requires backend `INACTIVITY_WARN_S=5 INACTIVITY_CANCEL_S=10`)
   ```ts
   import { test, expect } from '@playwright/test';
   import { startInterview, silentContext } from './helpers';

   test('silence shows the inactivity banner and then cancels the interview', async ({ browser }) => {
     const { ctx, close } = await silentContext(browser);
     const page = await ctx.newPage();
     try {
       const id = await startInterview(page);
       await expect(page.getByTestId('question-counter')).toBeVisible({ timeout: 60_000 });
       // Clock starts at playback_done; WARN at 5 s, CANCEL at 10 s total.
       const banner = page.getByTestId('inactivity-banner');
       await expect(banner).toBeVisible({ timeout: 60_000 });
       await expect(banner).toContainText(/ends in \d+s/);
       await expect(page.getByTestId('cancelled-screen')).toBeVisible({ timeout: 30_000 });
       await page.getByRole('link', { name: /partial report/i }).click();
       await expect(page).toHaveURL(new RegExp(`/interviews/${id}/report`));
       await expect(page.getByTestId('cancelled-banner')).toBeVisible({ timeout: 60_000 });
     } finally {
       await close();
     }
   });
   ```

   `tests/e2e/04-end-and-report.spec.ts`
   ```ts
   import { test, expect } from '@playwright/test';
   import { startInterview, counter } from './helpers';

   test('the End button aborts the interview and shows the ended screen', async ({ page }) => {
     await startInterview(page);
     await expect(page.getByTestId('question-counter')).toHaveText(/Question 1 of/, { timeout: 60_000 });
     await page.getByTestId('end-button').click();
     await expect(page.getByTestId('ended-screen')).toBeVisible({ timeout: 30_000 });
   });

   test('a completed interview produces a report with scores and per-question cards', async ({ page }) => {
     const id = await startInterview(page);
     await expect(page.getByTestId('question-counter')).toHaveText(/Question 1 of/, { timeout: 60_000 });
     // The fake mic loops answer.wav, so every question gets an answer; the seeded bank has 2 questions.
     await page.waitForURL(new RegExp(`/interviews/${id}/report`), { timeout: 300_000 });
     await expect(page.getByTestId('overall-score')).toContainText(/\d\.\d \/ 5/, { timeout: 120_000 });
     await expect(page.getByRole('progressbar').first()).toBeVisible();
     const cards = page.getByTestId('question-card');
     await expect(cards.first()).toBeVisible();
     expect(await cards.count()).toBeGreaterThanOrEqual(1);
     await expect(cards.first()).toContainText(/\/5/);
   });
   ```
   - Decision (IMPLEMENTATION_PLAN.md, pre-recorded for DECISIONS.md): the End button ends the interview as `ABORTED` per the overview; graded questions are saved, no final analysis runs, and `GET …/report` 404s. The room shows the `ended-screen`. Only a `COMPLETE` interview has a report, so spec 04's second test runs the seeded 2-question bank to completion. Keep the seeded e2e bank at 2 questions so the run stays under 5 minutes.

6. **Makefile** — root `Makefile` target (coordinate with AMI-01/AMI-02):
   ```make
   e2e:
   	cd tests/e2e && npx playwright test
   ```
   `README` (AMI-21) documents: run `INACTIVITY_WARN_S=5 INACTIVITY_CANCEL_S=10 LM_FAKE=1 make dev` in one terminal and `make e2e` in another.

7. **Bug reports** — `tests/e2e/BUGS.md`: one section per bug with Steps / Expected / Actual / Logs / Severity (high, medium, low). Nothing ships with an open high.

## Files to Modify

| File | Action | Description |
|------|--------|-------------|
| `tests/e2e/package.json` | Create | `@playwright/test`, `@supabase/supabase-js`, `typescript` |
| `tests/e2e/playwright.config.ts` | Create | Headed Chromium with fake media stream from `answer.wav` |
| `tests/e2e/global-setup.ts` | Create | Sign in/up, seed bank + rubric, save storage state |
| `tests/e2e/helpers.ts` | Create | `startInterview`, `counter`, `silentContext`, `seed` |
| `tests/e2e/fixtures/answer.wav` | Create | Recorded spoken answer (16-bit PCM WAV) |
| `tests/e2e/fixtures/silence.wav` | Create | 5 s of silence |
| `tests/e2e/01-start.spec.ts` | Create | Counter after greeting |
| `tests/e2e/02-answer.spec.ts` | Create | Counter advances |
| `tests/e2e/03-inactivity.spec.ts` | Create | Banner then cancellation |
| `tests/e2e/04-end-and-report.spec.ts` | Create | End → ended screen; completed interview → report with scores and cards |
| `tests/e2e/BUGS.md` | Create | Bug report log |
| `tests/e2e/.gitignore` | Create | `state/`, `test-results/`, `playwright-report/`, `node_modules/` |
| `Makefile` | Modify | `e2e` target |

## Tests

The spec files above are the tests. Run order and commands:

```bash
# terminal 1
INACTIVITY_WARN_S=5 INACTIVITY_CANCEL_S=10 LM_FAKE=1 make dev
# terminal 2
export E2E_EMAIL=qa@example.com E2E_PASSWORD=<from-your-env>
export PUBLIC_SUPABASE_URL=... PUBLIC_SUPABASE_ANON_KEY=...
make e2e
```

Expected: 4 passed, headed, with traces only on failure.

## Acceptance Criteria

- [ ] `make e2e` runs headed Chromium with the fake media stream and no real microphone
- [ ] Global setup signs the QA user in and seeds a bank and rubric through `/api`
- [ ] Spec 01: "Question 1 of N" appears after the greeting
- [ ] Spec 02: the counter advances after the recorded answer
- [ ] Spec 03: the banner appears after `INACTIVITY_WARN_S` and the cancellation screen after `INACTIVITY_CANCEL_S`; the report shows the cancelled banner
- [ ] Spec 04: End shows the ended screen (ABORTED); a completed interview yields a report page with an overall score, criterion bars and ≥1 question card
- [ ] The required backend env is documented in the ticket and README
- [ ] Every failure found is filed in `tests/e2e/BUGS.md` with steps, expected, actual, logs, severity
- [ ] All tests passing
- [ ] No TypeScript errors (`npm run check`)
- [ ] Linting passes (`npm run lint`)
