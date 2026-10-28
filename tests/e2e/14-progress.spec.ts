import { test, expect } from '@playwright/test';
import { apiAs, completeSession, seed } from './helpers';

// AMI-41: a second completed session of the same interview shows "Your progress on this interview"
// on its report: scores across attempts, deltas and the progress text.

type ProgressRow = { session_id: string | number; ended_at: string; overall_score: number | null };

test('a second attempt at the same interview shows its progress on the report', async ({ page }) => {
	test.setTimeout(900_000);
	const { interviewId } = seed();
	const progress = async () => (await apiAs('auth.json', 'GET', `/interviews/${interviewId}/progress`)).body as ProgressRow[];
	// Earlier specs (04b, 06, 09) normally complete one; run one if this spec runs alone.
	if ((await progress()).length === 0) await completeSession(page);
	const latest = await completeSession(page); // leaves the page on this session's report

	const rows = await progress();
	expect(rows.length, 'completed attempts of the interview').toBeGreaterThanOrEqual(2);
	expect(String(rows.at(-1)!.session_id), 'oldest first, so the newest is last').toBe(latest);
	expect(rows.every((r) => typeof r.overall_score === 'number')).toBe(true);

	const section = page.getByTestId('progress-section');
	await expect(section).toBeVisible({ timeout: 60_000 });
	await expect(section.getByRole('heading', { name: 'Your progress on this interview' })).toBeVisible();
	const detail = (await apiAs('auth.json', 'GET', `/interviews/${interviewId}`)).body as { attempts: number };
	expect(detail.attempts).toBeGreaterThanOrEqual(2);
});
