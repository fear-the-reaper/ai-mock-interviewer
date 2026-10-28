import { test, expect } from '@playwright/test';
import { statePath } from './env';

// AMI-36: an account without a profile row (ensure_user.py create --no-profile: a name, but not
// enough metadata for the app to create the row itself) gets "Complete your profile" first.
test.use({ storageState: statePath('auth-noprofile.json') });

test('an account without a profile is sent to "Complete your profile" and let through once it is saved', async ({ page }) => {
	await page.goto('/interviews');
	await page.waitForURL(/\/profile\/complete\?next=%2Finterviews/, { timeout: 30_000 });
	await expect(page.getByTestId('profile-complete')).toBeVisible();

	// Missing fields are reported inline and nothing is saved.
	await page.getByTestId('date-of-birth').fill('');
	await page.getByTestId('save-profile').click();
	await expect(page.locator('.field-error').first()).toBeVisible();
	await expect(page).toHaveURL(/\/profile\/complete/);

	await page.getByTestId('first-name').fill('Casey');
	await page.getByTestId('last-name').fill('Morgan');
	await page.getByTestId('date-of-birth').fill('1990-01-15');
	await page.getByTestId('country').selectOption('GB');
	await page.getByTestId('save-profile').click();
	await page.waitForURL(/\/interviews$/, { timeout: 30_000 });

	// The gate does not come back.
	await page.goto('/questions');
	await expect(page.getByTestId('question-row').first()).toBeVisible({ timeout: 30_000 });
	await expect(page).toHaveURL(/\/questions$/);
});
