import { test, expect } from '@playwright/test';
import { statePath } from './env';
import { apiAs, completeSession, sessionsOf, starterInterview } from './helpers';

// AMI-35, after the AMI-42 redesign: "Recent sessions" on the Interviews page (the home page now
// redirects there) lists sessions.

test('a completed session is in the practice history with its score, and its report opens', async ({ page }) => {
	test.setTimeout(540_000);
	// Earlier specs (04b, 06) normally leave a completed session; run one if this spec runs alone.
	const completed = async () =>
		(await sessionsOf('auth.json')).filter((r) => r.status === 'COMPLETE' && r.overall_score !== null);
	let done = await completed();
	if (done.length === 0) {
		await completeSession(page);
		done = await completed();
	}
	expect(done.length, 'a completed session with a report').toBeGreaterThan(0);
	const target = done[0]; // newest first, so it is on the first page of the history
	const score = (target.overall_score as number).toFixed(1); // the history shows "3.0"

	await page.goto('/');
	await page.waitForURL(/\/interviews$/, { timeout: 30_000 });
	await expect(page.getByRole('heading', { name: 'Recent sessions' })).toBeVisible({ timeout: 30_000 });
	const row = page
		.getByTestId('history-row')
		.filter({ has: page.locator(`a[data-testid="history-link"][href$="/sessions/${target.id}/report"]`) });
	await expect(row).toHaveCount(1);
	await expect(row).toHaveAttribute('data-status', 'COMPLETE');
	await expect(row.getByTestId('history-score')).toHaveText(score);
	await row.getByTestId('history-link').click();
	await page.waitForURL(new RegExp(`/sessions/${target.id}/report$`));
	await expect(page.getByTestId('overall-score')).toContainText(score);
});

test.describe('pagination', () => {
	// The fresh account (spec 08's), so the extra rows never touch the main user's history.
	test.use({ storageState: statePath('auth-fresh.json') });

	test('the history pages with "Show older sessions"', async ({ page }) => {
		// One page is 20 rows (frontend/src/lib/history.ts). Top up to 21 sessions of the starter
		// interview with REST calls only; a session row is created but never joined.
		const starter = await starterInterview('auth-fresh.json');
		const have = (await sessionsOf('auth-fresh.json')).length;
		for (let i = have; i < 21; i++) {
			const r = await apiAs('auth-fresh.json', 'POST', '/sessions', { interview_id: starter.id });
			expect(r.status, JSON.stringify(r.body)).toBe(201);
		}
		const total = (await sessionsOf('auth-fresh.json')).length;
		expect(total).toBeGreaterThan(20);

		await page.goto('/interviews');
		const rows = page.getByTestId('history-row');
		await expect(rows).toHaveCount(20, { timeout: 30_000 });
		await expect(page.getByTestId('load-more')).toHaveText('Show older sessions');
		await page.getByTestId('load-more').click();
		await expect(rows).toHaveCount(Math.min(total, 40));
		if (total < 40) await expect(page.getByTestId('load-more')).toHaveCount(0);
		// Rows without a report are listed with no link and a dash for the score.
		await expect(rows.last().getByTestId('history-score')).toHaveText('–');
		await expect(rows.last().getByTestId('history-link')).toHaveCount(0);
	});
});
