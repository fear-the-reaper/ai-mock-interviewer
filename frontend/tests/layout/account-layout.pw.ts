// The account pages at phone width (AMI-47): no horizontal scroll on sign-in, Forgot password
// and Choose a new password. Supabase is mocked at the network: the real supabase-js client
// reads a fake recovery link, and no request (and no email) leaves the browser.
import { test, expect, type Page } from '@playwright/test';

const USER = {
	id: 'u-layout',
	aud: 'authenticated',
	role: 'authenticated',
	email: 'sam@example.com',
	app_metadata: {},
	user_metadata: { first_name: 'Sam' },
	created_at: '2026-10-01T00:00:00Z'
};
// short fakes, as the no-credentials rule asks
const RECOVERY_LINK =
	'/reset-password#access_token=at-fake&refresh_token=rt-fake&expires_in=3600&token_type=bearer&type=recovery';

async function mockSupabase(page: Page) {
	await page.route('**/auth/v1/**', (route) => {
		const path = new URL(route.request().url()).pathname;
		if (path.endsWith('/recover')) return route.fulfill({ json: {} });
		if (path.endsWith('/user')) return route.fulfill({ json: USER });
		return route.fulfill({ status: 400, json: { code: 'unexpected', msg: 'not mocked' } });
	});
	await page.route('**/rest/v1/**', (route) => route.fulfill({ json: { id: USER.id } }));
}

async function noSideScroll(page: Page, what: string) {
	const wide = await page.evaluate(() => document.scrollingElement!.scrollWidth > innerWidth);
	expect(wide, `${what}: no horizontal scroll`).toBe(false);
}

test('account pages at 390 px: sign-in, forgot password, new password', async ({ page }) => {
	await mockSupabase(page);
	await page.setViewportSize({ width: 390, height: 844 });

	await page.goto('/login');
	await page.getByTestId('forgot-password').waitFor();
	await noSideScroll(page, 'sign in');

	await page.getByTestId('email').fill('sam@example.com');
	await page.getByTestId('forgot-password').click();
	await expect(page).toHaveURL(/\/forgot-password\?email=sam%40example\.com$/);
	await expect(page.getByTestId('email')).toHaveValue('sam@example.com');
	await page.getByTestId('send-reset').click();
	await page.getByTestId('reset-sent').waitFor();
	await noSideScroll(page, 'forgot password, sent');

	await page.goto(RECOVERY_LINK);
	await page.getByTestId('new-password').waitFor();
	// the tokens are gone from the address bar
	expect(page.url()).not.toMatch(/access_token|rt-fake|#./);
	await noSideScroll(page, 'new password');

	await page.goto('about:blank'); // an email link is a fresh page load, not a hash change
	await page.goto('/reset-password#error=access_denied&error_code=otp_expired');
	await page.getByTestId('reset-expired').waitFor();
	await noSideScroll(page, 'expired link');
});

test('the privacy notice and terms are public and fit 390 px (AMI-61)', async ({ page }) => {
	await mockSupabase(page);
	await page.setViewportSize({ width: 390, height: 844 });
	for (const path of ['/privacy', '/terms']) {
		await page.goto(path);
		await page.getByTestId('legal-page').waitFor();
		expect(page.url(), `${path}: no redirect to sign-in`).toMatch(new RegExp(`${path}$`));
		await noSideScroll(page, path);
	}
});
