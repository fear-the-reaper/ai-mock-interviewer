import { test, expect } from '@playwright/test';
import { expectOpening, interviewer, leave, progress, recordEvents, seed, startSession } from './helpers';

test('"Start interview" plays the opening, then shows question 1 as the line with the interviewer listening', async ({ page }) => {
	test.setTimeout(240_000);
	const events = recordEvents(page);
	await startSession(page);
	await expect(page.getByTestId('room-title')).toHaveText('E2E general');
	// The opening ends by asking question 1; once it has played, question 1 alone is the line.
	await expectOpening(page, events, seed().firstQuestion);
	expect(progress(events)).toEqual({ position: 1, total: seed().total });
	await expect(interviewer(page)).toHaveAttribute('data-state', /speaking|listening/, { timeout: 60_000 });
	await expect(page.getByTestId('persona-name')).not.toBeEmpty();
	await leave(page);
});
