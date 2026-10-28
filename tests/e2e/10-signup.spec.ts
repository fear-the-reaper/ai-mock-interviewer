import { test, expect } from '@playwright/test';
import crypto from 'node:crypto';
import { deleteAccount } from './helpers';

// AMI-36: sign-up collects first and last name, date of birth, country, email and password, then
// shows /signup/check-email. Signed out. The account it creates is deleted at the end.
// The project's mailer decides whether this path exists: with "Confirm email" off, sign-up signs in
// at once; Supabase's default mailer may refuse addresses outside the team. Both are skipped with
// the reason. E2E_SIGNUP_EMAIL sets an address the mailer accepts.
test.use({ storageState: { cookies: [], origins: [] } });

test('sign-up collects the profile and lands on the check-email page', async ({ page }) => {
	const email = process.env.E2E_SIGNUP_EMAIL || `e2e-signup-${crypto.randomBytes(4).toString('hex')}@example.com`;
	const password = crypto.randomBytes(18).toString('base64url');
	try {
		await page.goto('/login');
		await page.getByTestId('tab-sign-up').click();
		await page.getByTestId('first-name').fill('Jordan');
		await page.getByTestId('last-name').fill('Lee');
		await page.getByTestId('date-of-birth').fill('1992-05-20');
		await page.getByTestId('country').selectOption('GB');
		await page.getByTestId('email').fill(email);
		await page.getByTestId('password').fill(password);
		await page.getByTestId('sign-up').click();

		const outcome = async () => {
			const url = new URL(page.url());
			if (url.pathname.startsWith('/signup/check-email')) return 'check-email';
			if (url.pathname === '/' || url.pathname.startsWith('/profile/complete')) return 'signed-in';
			if ((await page.locator('[data-testid="auth-error"], .field-error').count()) > 0) return 'error';
			return '';
		};
		await expect.poll(outcome, { timeout: 30_000, intervals: [250] }).not.toBe('');
		const result = await outcome();
		if (result === 'signed-in') {
			test.skip(true, 'email confirmation is off in this Supabase project: sign-up signs in at once, so there is no check-email page');
		}
		if (result === 'error') {
			const msg = (await page.locator('[data-testid="auth-error"], .field-error').first().innerText()).trim();
			test.skip(/not authorized|rate limit|cannot be used/i.test(msg), `Supabase refused the address (${msg}); set E2E_SIGNUP_EMAIL`);
			throw new Error(`sign-up failed: ${msg}`);
		}
		await expect(page.getByTestId('check-email')).toBeVisible();
		await expect(page.getByTestId('sent-to')).toHaveText(email);
		await expect(page.getByTestId('resend')).toBeVisible();
		await expect(page.getByTestId('back-to-sign-in')).toHaveAttribute('href', /\/login$/);
	} finally {
		deleteAccount(email);
	}
});

test('sign-up shows field errors inline and sends nothing while the form is invalid', async ({ page }) => {
	await page.goto('/login');
	await page.getByTestId('tab-sign-up').click();
	await page.getByTestId('first-name').fill('Jordan');
	await page.getByTestId('email').fill('not-an-email');
	await page.getByTestId('sign-up').click();
	await expect(page.locator('.field-error').first()).toBeVisible();
	await expect(page).toHaveURL(/\/login/);
});
