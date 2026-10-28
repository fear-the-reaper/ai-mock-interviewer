import { test, expect } from '@playwright/test';
import {
	expectNoListeningBeforeFeedback,
	expectOpening,
	leave,
	questionLine,
	recordEvents,
	says,
	seed,
	startSession
} from './helpers';

test('Leave (with its confirmation) during the opening aborts the session and shows the ended screen', async ({ page }) => {
	const events = recordEvents(page);
	await startSession(page);
	await expectOpening(page, events);
	await leave(page);
	await expect(page.getByTestId('ended-screen')).toBeVisible({ timeout: 30_000 });
});

test('a completed interview goes through the feedback stage to the report', async ({ page }) => {
	// Opening + 2 questions (+ follow-ups with real models) + grading and analysis.
	test.setTimeout(480_000);
	const events = recordEvents(page);
	const id = await startSession(page);
	await expectOpening(page, events, seed().firstQuestion);

	// Feedback stage (docs/wave10-product.md §4): the closing line, then "Preparing your feedback…"
	// as the room's line while the interviewer stays thinking (BUGS.md #10), the spoken feedback,
	// then the report. The fake mic keeps looping, so the candidate may talk over the closing or the
	// feedback; the run must still end COMPLETE (BUGS.md #7; spec 06 forces that case).
	await expect.poll(() => says(events, 'closing').length, { timeout: 300_000, intervals: [250] }).toBe(1);
	await questionLine(page).filter({ hasText: 'Preparing your feedback…' }).waitFor({ state: 'visible', timeout: 120_000 });
	await expect.poll(() => says(events, 'feedback').length, { timeout: 120_000 }).toBe(1);
	expectNoListeningBeforeFeedback(events);

	await page.waitForURL(new RegExp(`/sessions/${id}/report`), { timeout: 120_000 });
	expect(events.find((e) => e.event === 'ended')?.status).toBe('COMPLETE');
	// The redesigned report (AMI-42): parts a report has data for are shown; older reports hide the rest.
	await expect(page.getByTestId('report')).toBeVisible({ timeout: 120_000 });
	await expect(page.getByTestId('overall-score')).toContainText(/\d\.\d\s*\/ 5/, { timeout: 120_000 });
	await expect(page.getByTestId('scores').getByTestId('score-bar').first()).toBeVisible();
	await expect(page.getByTestId('question-list').getByTestId('question-card')).toHaveCount(seed().total);
	await expect(page.getByTestId('take-again')).toBeVisible();
});
