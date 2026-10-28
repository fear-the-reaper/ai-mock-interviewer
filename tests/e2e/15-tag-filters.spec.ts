import { test, expect, type Page } from '@playwright/test';
import { questions } from './global-setup';

// AMI-42: the pill filters on Interviews and Questions. A tag pill on a row selects that tag's
// filter (clicking it again returns to All), and `?tag=` opens the page already filtered.
// No room is opened, so this spec makes no Gemini or Gemini Live call. Seeded data (global setup):
// the interview "E2E general" is the only one tagged `e2e`; the second seeded question is the only
// question tagged `teamwork`.

const exact = (t: string) => new RegExp(`^\\s*${t}\\s*$`);
const pill = (page: Page, label: string) =>
	page.getByTestId('filter-pill').filter({ hasText: new RegExp(`^\\s*${label}\\b`) });

test('Interviews: a row tag filters the list, clicking it again clears it, and ?tag= deep-links', async ({ page }) => {
	await page.goto('/interviews');
	const rows = page.getByTestId('interview-row');
	const mine = rows.filter({ hasText: 'E2E general' });
	await expect(mine).toHaveCount(1, { timeout: 30_000 });
	const all = await rows.count();
	expect(all, 'the seeded interview and the starter').toBeGreaterThanOrEqual(2);

	await mine.getByTestId('row-tag').filter({ hasText: exact('e2e') }).click();
	await expect(rows).toHaveCount(1);
	await expect(rows.first()).toContainText('E2E general');
	await expect(pill(page, 'e2e')).toHaveAttribute('aria-pressed', 'true');

	await rows.first().getByTestId('row-tag').filter({ hasText: exact('e2e') }).click();
	await expect(rows).toHaveCount(all);
	await expect(pill(page, 'All')).toHaveAttribute('aria-pressed', 'true');

	await page.goto('/interviews?tag=e2e');
	await expect(rows).toHaveCount(1, { timeout: 30_000 });
	await expect(rows.first()).toContainText('E2E general');
	await expect(pill(page, 'e2e')).toHaveAttribute('aria-pressed', 'true');

	await page.goto('/interviews?tag=no-such-tag');
	await expect(page.getByTestId('filter-empty')).toBeVisible({ timeout: 30_000 });
	await expect(rows).toHaveCount(0);
});

test('Questions: a row tag filters the list, clicking it again clears it, and ?tag= deep-links', async ({ page }) => {
	const teamwork = questions[1].question;
	await page.goto('/questions');
	const rows = page.getByTestId('question-row');
	const mine = rows.filter({ hasText: teamwork });
	await expect(mine).toHaveCount(1, { timeout: 30_000 });
	const all = await rows.count();
	expect(all, 'two seeded questions and the starters').toBeGreaterThanOrEqual(3);

	await mine.getByTestId('row-tag').filter({ hasText: exact('teamwork') }).click();
	await expect(rows).toHaveCount(1);
	await expect(rows.first()).toContainText(teamwork);
	await expect(pill(page, 'teamwork')).toHaveAttribute('aria-pressed', 'true');

	await rows.first().getByTestId('row-tag').filter({ hasText: exact('teamwork') }).click();
	await expect(rows).toHaveCount(all);

	await page.goto('/questions?tag=teamwork');
	await expect(rows).toHaveCount(1, { timeout: 30_000 });
	await expect(rows.first()).toContainText(teamwork);

	// A shared tag narrows to the rows that carry it, and every shown row carries it.
	await page.goto('/questions?tag=behavioural');
	await expect(rows.first()).toBeVisible({ timeout: 30_000 });
	const n = await rows.count();
	expect(n).toBeGreaterThanOrEqual(2);
	for (let i = 0; i < n; i++) {
		await expect(rows.nth(i).getByTestId('row-tag').filter({ hasText: exact('behavioural') })).toHaveCount(1);
	}
});
