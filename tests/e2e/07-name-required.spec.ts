import { test, expect } from '@playwright/test';
import { statePath } from './env';
import { apiAs, sessionsOf, starterInterview } from './helpers';

// AMI-32 ported to Wave 10: the account set up for this spec has a profile row (so the profile gate
// lets it through) but no name in its token (ensure_user.py create --no-name). It owns nothing, so
// it uses the starter interview.
test.use({ storageState: statePath('auth-nameless.json') });

test('an account without a name is asked for it on the interview page and cannot start without one', async ({ page }) => {
	const starter = await starterInterview('auth-nameless.json');
	await page.goto(`/interviews/${starter.id}`);
	await expect(page.getByTestId('interview-page')).toBeVisible({ timeout: 30_000 });
	await page.getByTestId('start-session').click();
	// POST /sessions answers 422 name_required; the page asks for the name instead of starting.
	await expect(page.getByTestId('form-error')).toContainText('Add your full name', { timeout: 30_000 });
	await expect(page.getByTestId('profile-name')).toBeVisible();
	await expect(page.getByTestId('start-session')).toBeDisabled();
	// A name enables Start; the spec clears it again without saving, so the account stays nameless.
	await page.getByTestId('profile-name').fill('Robin');
	await expect(page.getByTestId('start-session')).toBeEnabled();
	await page.getByTestId('profile-name').fill('   ');
	await expect(page.getByTestId('start-session')).toBeDisabled();
	await expect(page).toHaveURL(new RegExp(`/interviews/${starter.id}$`));
});

test('the API refuses a session for an account without a name (422 name_required)', async () => {
	const starter = await starterInterview('auth-nameless.json');
	const r = await apiAs('auth-nameless.json', 'POST', '/sessions', { interview_id: starter.id });
	expect(r.status, JSON.stringify(r.body)).toBe(422);
	expect((r.body as { detail?: unknown }).detail).toBe('name_required');
	expect(await sessionsOf('auth-nameless.json'), 'no session was created').toEqual([]);
});
