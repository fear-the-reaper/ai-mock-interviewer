import { test, expect } from '@playwright/test';
import { expectOpening, leave, progress, recordEvents, seed, startSession } from './helpers';

test('a spoken answer from the fake mic moves the interview to question 2', async ({ page }) => {
	test.setTimeout(300_000);
	const events = recordEvents(page);
	await startSession(page);
	await expectOpening(page, events, seed().firstQuestion);
	// answer.wav loops: 10 s silence, 19 s of speech, 3 s silence. Live's silence detection ends the
	// turn after the speech; Check moves on and the server sends progress 2. The room has no counter,
	// so the progress events are the evidence.
	await expect
		.poll(() => progress(events)?.position ?? 0, { timeout: 200_000, intervals: [1000] })
		.toBeGreaterThanOrEqual(2);
	await leave(page);
});
