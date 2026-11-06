import { describe, test, expect, vi, beforeEach } from 'vitest';
import { render, screen, within, fireEvent, waitFor } from '@testing-library/svelte';

const h = vi.hoisted(() => ({
	lib: {} as Record<string, ReturnType<typeof vi.fn>>,
	goto: vi.fn(),
	start: vi.fn()
}));
vi.mock('../../../lib/guard', () => ({ requireAuth: async () => true }));
vi.mock('$app/navigation', () => ({ goto: h.goto }));
vi.mock('$app/paths', () => ({
	resolve: (p: string, params?: Record<string, string>) =>
		params ? p.replace(/\[(\w+)\]/g, (_m, k: string) => params[k]) : p
}));
vi.mock('../../../lib/library', async (orig) => ({
	...(await orig<typeof import('../../../lib/library')>()),
	library: new Proxy({}, { get: (_t, k: string) => h.lib[k] })
}));
// the shared start code, spied on but real
vi.mock('../../../lib/start', async (orig) => {
	const real = await orig<typeof import('../../../lib/start')>();
	h.start.mockImplementation(real.startInterview);
	return { ...real, startInterview: h.start };
});

import Page from './+page.svelte';
import { clientLog } from '../../../lib/clientlog';

const T = ['residency', 'img', 'img-residency-template'];
const row = (
	id: number,
	type: string,
	attempts = 0,
	best: number | null = null,
	shared = true
) => ({
	id,
	title: `IMG Residency Template: ${type.replace('-interview', '')} interview`,
	interviewer_persona: `Dr. Person ${id}, the ${type}. Warm and direct.`,
	question_ids: [id * 10 + 2, id * 10 + 1],
	rubric_id: 'r',
	tags: [...T, type],
	shared,
	attempts,
	best_score: best
});
// as the API lists them (newest first), plus a user's own copy that keeps the tag
const LIST = [
	row(13, 'chair-interview'),
	row(11, 'resident-interview', 2, 3.6),
	row(99, 'pd-interview', 5, 4.2, false),
	row(12, 'faculty-interview'),
	row(10, 'pd-interview', 1, null)
];
const detail = (id: number) => {
	const r = LIST.find((x) => x.id === id)!;
	return {
		...r,
		// returned in another order than question_ids
		questions: [
			{
				id: id * 10 + 1,
				question: `Second question of ${id}`,
				key_points: [],
				tags: [],
				shared: true
			},
			{
				id: id * 10 + 2,
				question: `First question of ${id}`,
				key_points: [],
				tags: [],
				shared: true
			}
		]
	};
};

describe('/templates/img-residency (AMI-66)', () => {
	beforeEach(() => {
		clientLog.reset();
		h.goto.mockReset();
		h.start.mockClear();
		h.lib = {
			listInterviews: vi.fn(async () => LIST),
			getInterview: vi.fn(async (id: number) => detail(id)),
			startSession: vi.fn(async () => ({ id: 's-9' })),
			listAskQuestions: vi.fn(async (who: string) => [
				{ id: 1, text: `Ask the ${who}?`, who: [who] }
			])
		};
	});

	test('the four starters in order, with personas, questions, records and progress', async () => {
		render(Page);
		const steps = await screen.findAllByTestId('template-step');
		expect(h.lib.listInterviews).toHaveBeenCalledWith('img-residency-template');
		expect(steps).toHaveLength(4); // the user's own copy isn't part of the template
		expect(steps.map((s) => within(s).getByTestId('step-label').textContent)).toEqual([
			'1 · PD interview',
			'2 · Resident interview',
			'3 · Faculty interview',
			'4 · Chair interview'
		]);
		expect(within(steps[0]).getByRole('heading', { level: 2 }).textContent).toBe(
			'IMG Residency Template: pd interview'
		);
		expect(within(steps[0]).getByTestId('step-persona').textContent?.trim()).toBe(
			'Dr. Person 10, the pd-interview'
		);
		expect(
			within(within(steps[0]).getByTestId('step-questions'))
				.getAllByRole('listitem')
				.map((li) => li.textContent)
		).toEqual(['First question of 10', 'Second question of 10']);
		expect(within(steps[0]).getByTestId('step-record').textContent).toBe('Practised 1 time');
		expect(within(steps[1]).getByTestId('step-record').textContent).toBe(
			'Practised 2 times · best 3.6'
		);
		expect(within(steps[2]).getByTestId('step-record').textContent).toBe('Not practised yet');
		expect(screen.getByTestId('template-progress').textContent?.trim()).toBe('2 of 4 practised');
		expect(within(steps[3]).getByTestId('step-open').getAttribute('href')).toBe('/interviews/13');
		expect(document.title).toBe('IMG Residency Template · AMI');
	});

	test('each ask list asks for its own interview type', async () => {
		render(Page);
		await screen.findAllByTestId('template-step');
		await waitFor(() => expect(screen.getAllByTestId('ask-questions')).toHaveLength(4));
		expect(h.lib.listAskQuestions.mock.calls.map((c) => c[0])).toEqual([
			'pd-interview',
			'resident-interview',
			'faculty-interview',
			'chair-interview'
		]);
		expect(screen.getAllByTestId('ask-questions')[3].textContent).toContain(
			'Questions you could ask the chair'
		);
	});

	test('Start uses the interview page’s start code and opens Before you start', async () => {
		render(Page);
		const steps = await screen.findAllByTestId('template-step');
		await fireEvent.click(within(steps[2]).getByTestId('step-start'));
		await waitFor(() => expect(h.goto).toHaveBeenCalledWith('/sessions/s-9/room'));
		expect(h.start).toHaveBeenCalledWith(12, {
			fullName: null,
			returnTo: '/templates/img-residency'
		});
		expect(h.lib.startSession).toHaveBeenCalledWith(12);
	});

	test('if the list or a detail fails, the error shows and the client log has it', async () => {
		h.lib.getInterview.mockRejectedValueOnce(new Error('network down'));
		render(Page);
		expect((await screen.findByTestId('template-error')).textContent).toContain('network down');
		expect(screen.queryByTestId('template-step')).toBeNull();
		expect(clientLog.recent().at(-1)).toMatchObject({
			area: 'page',
			level: 'error',
			msg: 'template page could not load: Error: network down'
		});
	});
});
