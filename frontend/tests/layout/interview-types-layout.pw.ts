// AMI-64 at phone width: the IMG Residency Template group on Interviews, and "Questions you could
// ask" on an interview page and in a report. Supabase and the API are mocked in the browser,
// with a fake signed-in session; nothing leaves the machine.
import { test, expect, type Page } from '@playwright/test';
import { readFileSync } from 'node:fs';

function supabaseRef(): string {
	let url = process.env.PUBLIC_SUPABASE_URL ?? '';
	try {
		url ||= /^PUBLIC_SUPABASE_URL=(.+)$/m.exec(readFileSync('.env', 'utf8'))?.[1]?.trim() ?? '';
	} catch {
		/* no .env: the dev server would not start either */
	}
	return new URL(url).hostname.split('.')[0];
}

const USER = {
	id: 'u-layout',
	aud: 'authenticated',
	role: 'authenticated',
	email: 'sam@example.com',
	app_metadata: {},
	user_metadata: { first_name: 'Sam', last_name: 'Lee' },
	created_at: '2026-10-01T00:00:00Z'
};
const T = ['residency', 'img', 'img-residency-template'];
const iv = (id: number, title: string, tags: string[], persona: string) => ({
	id,
	title,
	interviewer_persona: persona,
	question_ids: [1, 2],
	rubric_id: 'r',
	rubric_title: 'Residency interview',
	tags,
	shared: true,
	question_count: 6,
	attempts: 0,
	best_score: null
});
export const INTERVIEWS = [
	iv(
		2,
		'General interview',
		[],
		'Maya, a warm but direct hiring manager at a mid-size software company.'
	),
	iv(
		3,
		'Residency: core interview',
		['residency', 'pd-interview'],
		'Dr. Daniel Reyes, associate program director.'
	),
	iv(
		13,
		'IMG Residency Template: chair interview',
		[...T, 'chair-interview'],
		'Dr. Ruth Adeyemi, chair of the department of medicine.'
	),
	iv(
		11,
		'IMG Residency Template: resident interview',
		[...T, 'resident-interview'],
		'Dr. Luis Ortega, a PGY-2 resident who also trained abroad.'
	),
	iv(
		12,
		'IMG Residency Template: faculty interview',
		[...T, 'faculty-interview'],
		'Dr. Mei Tan, an attending who runs the teaching rounds.'
	),
	iv(
		10,
		'IMG Residency Template: PD interview',
		[...T, 'pd-interview'],
		'Dr. Anita Kapoor, program director of a community residency program.'
	)
];
const QUESTIONS = [
	{
		id: 1,
		question: 'Where do you see yourself in ten years?',
		key_points: ['a'],
		tags: ['residency', 'chair-interview'],
		shared: true
	},
	{
		id: 2,
		question: 'How would you improve care for underserved patients?',
		key_points: ['a'],
		tags: ['residency', 'health-policy', 'chair-interview'],
		shared: true
	}
];
export const ASK_CHAIR = [
	{ id: 65, text: 'Where do you see the department in five years?', who: ['chair-interview'] },
	{
		id: 66,
		text: 'How do residents help shape the program’s direction?',
		who: ['pd-interview', 'chair-interview']
	}
];
const SESSION = {
	id: 's-1',
	status: 'COMPLETE',
	started_at: '2026-11-05T10:00:00Z',
	ended_at: '2026-11-05T10:24:00Z',
	interview_id: 13,
	interview_snapshot: {
		title: 'IMG Residency Template: chair interview',
		interviewer_persona: INTERVIEWS[2].interviewer_persona,
		questions: QUESTIONS,
		tags: [...T, 'chair-interview']
	},
	rubric_snapshot: {
		title: 'Residency interview',
		criteria: [
			{ id: 'communication', name: 'Communication & empathy', weight: 2, description: '' },
			{ id: 'motivation', name: 'Motivation & fit', weight: 1, description: '' }
		]
	}
};
const REPORT = {
	interview_id: 's-1',
	session_id: 's-1',
	overall_score: 3.6,
	criteria: { communication: 3.8, motivation: 3.2 },
	interview_summary: 'You described your path into medicine and your interest in community care.',
	questions: [
		{
			position: 1,
			question_id: '1',
			asked_text: QUESTIONS[0].question,
			followups: [],
			result: {
				transcript: 'I see myself leading a quality improvement team.',
				criteria: [
					{ id: 'communication', score: 4, evidence: [], reason: 'Clear' },
					{ id: 'motivation', score: 3, evidence: [], reason: 'Some detail' }
				],
				covered_points: ['a'],
				missed_points: [],
				should_have_said: [],
				avoid_saying: []
			},
			score: 3.67,
			metrics: {
				answer_seconds: 48,
				words: 120,
				words_per_minute: 150,
				time_to_first_word_s: 1.1,
				fillers_per_100_words: 2.1,
				followups_needed: 0
			},
			status: 'graded',
			prompt_version: 'grade-v1'
		}
	],
	analysis: {
		summary: 'Clear and specific.',
		strengths: ['A clear long-term plan'],
		improvements: [],
		say_more: [],
		avoid_saying: []
	},
	prompt_version: 'analyze-v4'
};

export async function mockApp(page: Page, opts: { askFails?: boolean } = {}) {
	const ref = supabaseRef();
	const session = {
		access_token: 'at-fake',
		refresh_token: 'rt-fake',
		token_type: 'bearer',
		expires_in: 3600,
		expires_at: Math.floor(Date.now() / 1000) + 3600,
		user: USER
	};
	await page.addInitScript(
		([k, v]) => localStorage.setItem(k, v),
		[`sb-${ref}-auth-token`, JSON.stringify(session)]
	);
	await page.route('**/auth/v1/**', (r) => r.fulfill({ json: USER }));
	await page.route('**/rest/v1/**', (r) => r.fulfill({ json: { id: USER.id } }));
	await page.route('**/api/**', (r) => {
		const path = new URL(r.request().url()).pathname;
		if (path === '/api/interviews') {
			const tag = new URL(r.request().url()).searchParams.get('tag');
			return r.fulfill({ json: tag ? INTERVIEWS.filter((x) => x.tags.includes(tag)) : INTERVIEWS });
		}
		const one = /^\/api\/interviews\/(\d+)$/.exec(path);
		if (one) {
			const row = INTERVIEWS.find((x) => x.id === Number(one[1]));
			return row
				? r.fulfill({ json: { ...row, questions: QUESTIONS } })
				: r.fulfill({ status: 404, json: { detail: 'not found' } });
		}
		if (path === '/api/questions') return r.fulfill({ json: QUESTIONS });
		if (path === '/api/rubrics')
			return r.fulfill({
				json: [{ id: 'r', data: SESSION.rubric_snapshot, created_at: '', shared: true }]
			});
		if (path === '/api/ask-questions')
			return opts.askFails
				? r.fulfill({ status: 500, json: { detail: 'boom' } })
				: r.fulfill({ json: ASK_CHAIR });
		if (path === '/api/sessions') return r.fulfill({ json: [] });
		if (path === '/api/sessions/s-1') return r.fulfill({ json: SESSION });
		if (path === '/api/sessions/s-1/report') return r.fulfill({ json: REPORT });
		if (path === '/api/client-logs') return r.fulfill({ status: 204 });
		return r.fulfill({ status: 404, json: { detail: 'not mocked' } });
	});
}

async function noSideScroll(page: Page, what: string) {
	const wide = await page.evaluate(() => document.scrollingElement!.scrollWidth > innerWidth);
	expect(wide, `${what}: no horizontal scroll`).toBe(false);
}

test('interview types at 390 px: the template group, the ask list on the interview and in the report', async ({
	page
}) => {
	await mockApp(page);
	await page.setViewportSize({ width: 390, height: 844 });

	await page.goto('/interviews');
	const group = page.getByTestId('template-group');
	await group.waitFor();
	await expect(group.getByRole('heading', { level: 2 })).toHaveText('IMG Residency Template');
	await expect(group.getByTestId('interview-link')).toHaveText([
		'IMG Residency Template: PD interview',
		'IMG Residency Template: resident interview',
		'IMG Residency Template: faculty interview',
		'IMG Residency Template: chair interview'
	]);
	await noSideScroll(page, 'interviews');

	await page.goto('/interviews/13');
	const ask = page.getByTestId('ask-questions');
	await ask.waitFor();
	await ask.locator('summary').click();
	await expect(page.getByTestId('ask-question')).toHaveCount(2);
	await expect(page.getByTestId('ask-question').first()).toBeVisible();
	await noSideScroll(page, 'interview page');

	await page.goto('/sessions/s-1/report');
	await page.getByTestId('report-ask').waitFor();
	await expect(page.getByTestId('report-ask')).toContainText('Questions you could ask the chair');
	await noSideScroll(page, 'report');
});

test('when the ask list call fails, the interview page simply has no list', async ({ page }) => {
	await mockApp(page, { askFails: true });
	await page.setViewportSize({ width: 390, height: 844 });
	await page.goto('/interviews/13');
	await page.getByTestId('start-session').waitFor();
	await page.waitForTimeout(500);
	await expect(page.getByTestId('ask-questions')).toHaveCount(0);
});

test('the template page and a template interview’s breadcrumb at 390 px (AMI-66)', async ({
	page
}) => {
	await mockApp(page);
	await page.setViewportSize({ width: 390, height: 844 });
	await page.goto('/interviews');
	await page.getByTestId('template-link').click();
	await expect(page).toHaveURL(/\/templates\/img-residency$/);
	await expect(page.getByTestId('template-step')).toHaveCount(4);
	await expect(page.getByTestId('step-label')).toHaveText([
		'1 · PD interview',
		'2 · Resident interview',
		'3 · Faculty interview',
		'4 · Chair interview'
	]);
	await expect(page.getByTestId('template-progress')).toHaveText('0 of 4 practised');
	await noSideScroll(page, 'template page');
	await expect(page).toHaveTitle('IMG Residency Template · AMI');

	await page.getByTestId('step-open').nth(3).click();
	await page.getByTestId('crumb-parent').waitFor();
	await expect(page.getByTestId('crumb-parent')).toHaveAttribute(
		'href',
		'/templates/img-residency'
	);
	await noSideScroll(page, 'template interview');
});
