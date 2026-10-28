import { test, expect, type Page } from '@playwright/test';
import { statePath } from './env';
import { STARTER_RUBRIC_ID, apiAs, expectOpening, leave, recordEvents, startSession, starterInterview } from './helpers';

// AMI-34/AMI-37: starter content (migrations 0002 and 0003) for an account with nothing of its own.
// Global setup creates this account fresh for every run (named, with a profile, nothing seeded).
test.use({ storageState: statePath('auth-fresh.json') });

/** Every starter row on a list page carries the "Starter" badge and no Delete button. */
async function expectStarterRows(page: Page, path: string, rowTestId: string, count: number) {
	await page.goto(path);
	const rows = page.getByTestId(rowTestId);
	await expect(rows.first()).toBeVisible({ timeout: 30_000 });
	const starters = rows.filter({ has: page.getByTestId('starter-badge') });
	await expect(starters, `${path}: starter rows`).toHaveCount(count);
	for (let i = 0; i < count; i++) {
		await expect(starters.nth(i).getByTestId('starter-badge')).toHaveText('Starter');
		await expect(starters.nth(i).getByTestId('delete-button'), `${path}: no Delete on a starter`).toHaveCount(0);
	}
}

test('a new account sees the starter questions, interview and rubric, marked Starter and read-only', async ({ page }) => {
	await expectStarterRows(page, '/questions', 'question-row', 4);
	await expectStarterRows(page, '/interviews', 'interview-row', 1);
	await expectStarterRows(page, '/rubrics', 'item-row', 1);

	const starter = await starterInterview('auth-fresh.json');
	expect(starter.question_count).toBe(4);
	expect(starter.rubric_id).toBe(STARTER_RUBRIC_ID);
	expect((await apiAs('auth-fresh.json', 'DELETE', `/questions/${starter.question_ids[0]}`)).status).toBe(403);
	expect((await apiAs('auth-fresh.json', 'DELETE', `/interviews/${starter.id}`)).status).toBe(403);
	expect((await apiAs('auth-fresh.json', 'DELETE', `/rubrics/${STARTER_RUBRIC_ID}`)).status).toBe(403);
	const patch = await apiAs('auth-fresh.json', 'PATCH', `/interviews/${starter.id}`, { title: 'Mine now' });
	expect(patch.status, 'starter interviews are read-only').toBe(403);
});

test('a new account starts a session of the starter interview from its page', async ({ page }) => {
	const starter = await starterInterview('auth-fresh.json');
	const events = recordEvents(page);
	// The interview's page is its editor (AMI-42), read-only for a starter.
	await page.goto(`/interviews/${starter.id}`);
	await expect(page.getByTestId('starter-badge')).toHaveText('Starter', { timeout: 30_000 });
	await expect(page.getByTestId('delete-button')).toHaveCount(0);
	await expect(page.getByTestId('chosen-question')).toHaveCount(4);
	await expect(page.getByTestId('toggle-library'), 'no editing a starter').toHaveCount(0);
	await startSession(page, starter.id, 'auth-fresh.json');
	await expectOpening(page, events);
	await expect(page.getByTestId('room-title')).toHaveText(starter.title);
	await leave(page);
	await expect(page.getByTestId('ended-screen')).toBeVisible({ timeout: 30_000 });
});
