import { test, expect } from '@playwright/test';
import crypto from 'node:crypto';
import { apiAs, expectOpening, leave, recordEvents, seed, startSession } from './helpers';

// AMI-37/AMI-39: build two questions in the library, an interview from them with a persona, then
// start a session of it. A unique tag keeps this run's rows apart; they are deleted at the end.

test('the builder creates questions and an interview, and a session of it starts', async ({ page }) => {
	test.setTimeout(300_000);
	const tag = `e2e${crypto.randomBytes(3).toString('hex')}`;
	const texts = [`Tell me about a project you are proud of (${tag}).`, `What would you do differently next time (${tag})?`];
	const title = `E2E built ${tag}`;
	let interviewId: number | null = null;
	try {
		await page.goto('/questions');
		for (const text of texts) {
			await page.getByTestId('new-question').click();
			const form = page.getByTestId('question-form');
			await form.getByTestId('question-text').fill(text);
			if ((await form.getByTestId('key-point').count()) === 0) {
				await form.getByRole('button', { name: 'Add key point' }).click();
			}
			await form.getByTestId('key-point').first().fill('A concrete example with an outcome');
			await form.getByTestId('tag-input').fill(tag);
			await form.getByTestId('tag-input').press('Enter');
			await expect(form.getByTestId('tag-chip')).toContainText(tag);
			await form.getByTestId('save-question').click();
			await expect(page.getByTestId('question-row').filter({ hasText: text })).toHaveCount(1, { timeout: 30_000 });
		}
		const mine = (await apiAs('auth.json', 'GET', `/questions?tag=${tag}`)).body as { question: string; tags: string[] }[];
		expect(mine.map((q) => q.question).sort()).toEqual([...texts].sort());
		expect(mine.every((q) => q.tags.includes(tag))).toBe(true);

		await page.goto('/interviews/new');
		const b = page.getByTestId('interview-builder');
		await expect(b).toBeVisible({ timeout: 30_000 });
		await b.getByTestId('interview-title').fill(title);
		await b.getByTestId('persona').fill('Riley, a thoughtful engineering lead. Asks short, clear questions.');
		// The library is behind "Add from library"; its search box appears only past 8 questions.
		await b.getByTestId('toggle-library').click();
		await expect(b.getByTestId('library')).toBeVisible();
		if ((await b.getByTestId('library-search').count()) > 0) await b.getByTestId('library-search').fill(tag);
		const mineInLibrary = b.getByTestId('library-question').filter({ hasText: tag });
		await expect(mineInLibrary).toHaveCount(2, { timeout: 30_000 });
		for (const text of texts) {
			await b.getByTestId('library-question').filter({ hasText: text }).getByTestId('add-question').click();
		}
		await expect(b.getByTestId('chosen-question')).toHaveCount(2);
		await expect(b.getByTestId('chosen-question').first()).toContainText(texts[0]);
		await expect(b.getByTestId('question-count')).toContainText('2');
		await b.getByTestId('rubric-select').selectOption(seed().rubricId);
		await b.getByTestId('save-interview').click();

		await page.waitForURL(/\/interviews\/\d+$/, { timeout: 30_000 });
		interviewId = Number(new URL(page.url()).pathname.split('/').pop());
		// The interview's page is its editor (AMI-42): the saved values are back in the fields.
		const editor = page.getByTestId('interview-page');
		await expect(editor.getByTestId('interview-title')).toHaveValue(title, { timeout: 30_000 });
		await expect(editor.getByTestId('persona')).toHaveValue(/^Riley/);
		const listed = editor.getByTestId('chosen-question');
		await expect(listed).toHaveCount(2);
		await expect(listed.first()).toContainText(texts[0]); // order kept

		const events = recordEvents(page);
		await startSession(page, interviewId);
		await expectOpening(page, events, texts[0]);
		await expect(page.getByTestId('room-title')).toHaveText(title);
		await leave(page);
		await expect(page.getByTestId('ended-screen')).toBeVisible({ timeout: 30_000 });
	} finally {
		if (interviewId !== null) await apiAs('auth.json', 'DELETE', `/interviews/${interviewId}`);
		const left = (await apiAs('auth.json', 'GET', `/questions?tag=${tag}`)).body as { id: number }[] | null;
		for (const q of left ?? []) await apiAs('auth.json', 'DELETE', `/questions/${q.id}`);
	}
});
