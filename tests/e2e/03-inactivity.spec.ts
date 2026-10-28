import { test, expect } from '@playwright/test';
import { expectOpening, recordEvents, seed, silentContext, startSession } from './helpers';

// Backend must run with INACTIVITY_WARN_S=15 INACTIVITY_CANCEL_S=30 (see README.md). The clock runs
// from the end of the opening, which asks question 1: a silent candidate is nudged, then cancelled.
test('silence shows the inactivity banner and then cancels the interview', async () => {
	const { ctx, close } = await silentContext();
	const page = await ctx.newPage();
	const events = recordEvents(page);
	try {
		const id = await startSession(page);
		await expectOpening(page, events, seed().firstQuestion);
		// The banner shows the countdown and is hidden again while the nudge is spoken, so check it
		// in one assertion rather than visible-then-text.
		await expect(page.getByTestId('inactivity-banner')).toHaveText(/\d+/, { timeout: 60_000 });
		await expect(page.getByTestId('cancelled-screen')).toBeVisible({ timeout: 60_000 });
		await page.goto(`/sessions/${id}/report`);
		await expect(page.getByTestId('cancelled-banner')).toBeVisible({ timeout: 60_000 });
	} finally {
		await close();
	}
});
