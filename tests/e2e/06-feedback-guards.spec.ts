import { test, expect, type Page } from '@playwright/test';
import {
	REPROMPT_RE,
	expectOpening,
	indexAfter,
	interviewLogLines,
	recordEvents,
	says,
	scriptableMic,
	seed,
	setFileMic,
	speak,
	leave,
	startSession,
	waitForMic,
	type ServerEvent
} from './helpers';

// Guards for the interruption fixes (BUGS.md #7, #11), ported to sessions (Wave 10). The mic is
// scriptable: the looping fake file can be silenced and fixtures/speech.wav (~19 s) is played on cue.

const ended = (events: ServerEvent[]) => events.find((e) => e.event === 'ended')?.status;
const index = (events: ServerEvent[], kind: string) => events.findIndex((e) => e.event === 'say' && e.kind === kind);
const isState = (state: string) => (e: ServerEvent) => e.event === 'state' && e.state === state;
const isInterrupted = (e: ServerEvent) => e.event === 'interrupted';

/** No re-prompt or give-up for the line under test: only log lines inside its window count, because
 *  the #8 mechanism may legitimately re-prompt an earlier line Live did not speak (`<no speech>`). */
async function expectNoRepromptsBetween(id: string, fromMs: number, toMs?: number) {
	await new Promise((r) => setTimeout(r, 1_000)); // let the log flush
	const lines = interviewLogLines(id, REPROMPT_RE, fromMs, toMs);
	if (lines === null) {
		test.info().annotations.push({ type: 're-prompts', description: 'interview log not on this machine: unchecked' });
		return;
	}
	expect(lines, 're-prompts ("Call next_line now.") for the line under test').toEqual([]);
}

async function reachClosing(page: Page, events: ServerEvent[]) {
	await scriptableMic(page);
	const id = await startSession(page);
	await expectOpening(page, events, seed().firstQuestion);
	await expect.poll(() => says(events, 'closing').length, { timeout: 300_000, intervals: [250] }).toBe(1);
	await setFileMic(page, false);
	return id;
}

async function expectReport(page: Page, id: string) {
	await page.waitForURL(new RegExp(`/sessions/${id}/report`), { timeout: 120_000 });
	await expect(page.getByTestId('overall-score')).toContainText(/\d\.\d\s*\/ 5/, { timeout: 120_000 });
	await expect(page.getByTestId('question-card')).toHaveCount(seed().total);
}

test('talking over the spoken feedback ends COMPLETE at once with the report', async ({ page }) => {
	test.setTimeout(480_000);
	const events = recordEvents(page);
	const id = await reachClosing(page, events);
	const feedback = () => index(events, 'feedback');
	await expect.poll(() => feedback() >= 0, { timeout: 120_000, intervals: [100] }).toBe(true);
	const feedbackAt = Date.now() - 500;
	await expect.poll(() => indexAfter(events, feedback(), isState('saying')) >= 0, { timeout: 60_000, intervals: [100] }).toBe(true);
	expect(await speak(page)).toBeGreaterThan(10);
	await expect
		.poll(() => indexAfter(events, feedback(), isInterrupted) >= 0, { timeout: 15_000, intervals: [100] })
		.toBe(true);
	const interruptedAt = Date.now();
	// BUGS.md #11: an interrupted feedback line counts as delivered and ends the interview at once.
	await expect.poll(() => ended(events), { timeout: 10_000, intervals: [100] }).toBe('COMPLETE');
	test.info().annotations.push({
		type: 'seconds from the interruption to ended COMPLETE',
		description: ((Date.now() - interruptedAt) / 1000).toFixed(1)
	});
	expect(says(events, 'feedback'), 'feedback line re-delivered').toHaveLength(1);
	await expectReport(page, id);
	await expectNoRepromptsBetween(id, feedbackAt);
});

test('ending during the feedback stage still ends COMPLETE with the report', async ({ page }) => {
	test.setTimeout(480_000);
	const events = recordEvents(page);
	const id = await reachClosing(page, events);
	// End once the closing line has started (an End before it starts is ABORTED by design).
	await expect
		.poll(() => indexAfter(events, index(events, 'closing'), isState('saying')) >= 0, { timeout: 60_000, intervals: [100] })
		.toBe(true);
	await leave(page);
	await expect.poll(() => ended(events), { timeout: 60_000 }).toBe('COMPLETE');
	await expectReport(page, id);
});

test('interrupting a question 1 s in: it is not repeated and the speech is judged as the answer', async ({ page }) => {
	test.setTimeout(300_000);
	const events = recordEvents(page);
	await scriptableMic(page);
	const id = await startSession(page);
	await waitForMic(page);
	await setFileMic(page, false); // only scripted speech from here on
	await expectOpening(page, events);

	// The opening ends by asking question 1: answer it once the opening has played.
	const opening = () => index(events, 'opening');
	await expect
		.poll(() => indexAfter(events, indexAfter(events, opening(), isState('saying')), isState('listening')) >= 0, {
			timeout: 90_000,
			intervals: [200]
		})
		.toBe(true);
	await speak(page);

	// The line into question 2 (the last): start talking 1 s after the interviewer starts saying it.
	await expect
		.poll(() => indexAfter(events, index(events, 'question'), isState('saying')) >= 0, { timeout: 120_000, intervals: [100] })
		.toBe(true);
	const q2 = index(events, 'question');
	const q2At = Date.now() - 500;
	await page.waitForTimeout(1_000);
	await speak(page);
	await expect.poll(() => indexAfter(events, q2, isInterrupted) >= 0, { timeout: 15_000, intervals: [100] }).toBe(true);

	// The speech is judged as question 2's answer: the next line is the closing (the fake Check always
	// moves on, and question 2 is the last). The question is not repeated: no re-delivery and no other
	// line between it and the closing.
	const closing = () => index(events, 'closing');
	await expect.poll(() => closing() > q2, { timeout: 120_000, intervals: [500] }).toBe(true);
	const closingAt = Date.now();
	const lines = events
		.slice(q2 + 1, closing())
		.filter((e) => e.event === 'say' && e.kind !== 'empty' && String(e.text ?? '') !== '');
	expect(lines, `lines between question 2 and the closing: ${JSON.stringify(lines)}`).toEqual([]);
	expect(says(events, 'question'), 'question 2 re-delivered').toHaveLength(1);
	await leave(page);
	await expectNoRepromptsBetween(id, q2At, closingAt);
});
