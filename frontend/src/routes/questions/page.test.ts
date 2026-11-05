import { describe, test, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/svelte';

const h = vi.hoisted(() => ({
	lib: {} as Record<string, ReturnType<typeof vi.fn>>,
	url: new URL('http://localhost/questions')
}));
vi.mock('../../lib/guard', () => ({ requireAuth: async () => true }));
vi.mock('$app/paths', () => ({ resolve: (p: string) => p }));
vi.mock('$app/state', () => ({
	page: {
		get url() {
			return h.url;
		}
	}
}));
vi.mock('../../lib/library', async (orig) => {
	const real = await orig<typeof import('../../lib/library')>();
	return {
		...real,
		library: new Proxy({}, { get: (_t, k: string) => h.lib[k] })
	};
});

import Page from './+page.svelte';
import { ApiError } from '../../lib/api';

const rows = () => [
	{
		id: 1,
		question: 'Starter challenge?',
		key_points: ['context'],
		tags: ['behavioural'],
		shared: true
	},
	{ id: 2, question: 'My rate limiter?', key_points: [], tags: ['backend'], shared: false }
];

describe('/questions', () => {
	beforeEach(() => {
		h.url = new URL('http://localhost/questions');
		h.lib = {
			listQuestions: vi.fn(async () => rows()),
			listInterviews: vi.fn(async () => [
				{ id: 4, title: 'Backend round', question_ids: [2], shared: false }
			]),
			updateInterview: vi.fn(async (id, i) => ({ id, ...i })),
			createQuestion: vi.fn(async (q) => ({ id: 9, shared: false, ...q })),
			updateQuestion: vi.fn(async (id, q) => ({ id, shared: false, ...q })),
			deleteQuestion: vi.fn(async () => undefined),
			importQuestions: vi.fn(async () => [
				{ id: 10, question: 'Imported?', key_points: [], tags: [], shared: false }
			])
		};
		vi.spyOn(window, 'confirm').mockReturnValue(true);
	});

	test('own first; a row expands to its key points; starters offer Duplicate to edit', async () => {
		render(Page);
		const items = await screen.findAllByTestId('question-row');
		expect(items[0].textContent).toContain('My rate limiter?');
		expect(items[1].querySelector('[data-testid="starter-badge"]')).not.toBeNull();
		await fireEvent.click(items[1].querySelector('[data-testid="question-toggle"]')!);
		expect(items[1].textContent).toContain('context');
		expect(items[1].querySelector('[data-testid="delete-button"]')).toBeNull();
		expect(items[1].querySelector('[data-testid="edit"]')).toBeNull();
		expect(items[1].querySelector('[data-testid="duplicate"]')?.textContent).toBe(
			'Duplicate to edit'
		);
		await fireEvent.click(items[1].querySelector('[data-testid="duplicate"]')!);
		await waitFor(() =>
			expect(h.lib.createQuestion).toHaveBeenCalledWith({
				question: 'Starter challenge?',
				key_points: ['context'],
				tags: ['behavioural']
			})
		);
		expect(await screen.findByTestId('question-form')).toBeTruthy();
	});

	test('a question in use explains which interview uses it', async () => {
		h.lib.deleteQuestion.mockRejectedValue(
			new ApiError(409, 'question_in_use', { detail: 'question_in_use', interviews: [4] })
		);
		render(Page);
		const items = await screen.findAllByTestId('question-row');
		await fireEvent.click(items[0].querySelector('[data-testid="question-toggle"]')!);
		await fireEvent.click(items[0].querySelector('[data-testid="delete-button"]')!);
		expect((await screen.findByTestId('row-error')).textContent).toContain('Used by Backend round');
	});

	test('filter pills, row tag pills and search narrow the list; import adds rows', async () => {
		render(Page);
		await screen.findAllByTestId('question-row');
		expect(screen.getAllByTestId('filter-pill').map((p) => p.textContent)).toEqual([
			'All 2',
			'Starter 1',
			'backend 1',
			'behavioural 1'
		]);
		await fireEvent.click(screen.getAllByTestId('filter-pill')[2]);
		expect(screen.getAllByTestId('question-row')).toHaveLength(1);
		// a tag pill on a row selects the same filter; clicking it again returns to All
		const rowTag = screen.getByTestId('row-tag');
		expect(rowTag.getAttribute('aria-pressed')).toBe('true');
		await fireEvent.click(rowTag);
		expect(screen.getAllByTestId('question-row')).toHaveLength(2);
		await fireEvent.click(screen.getAllByTestId('row-tag')[1]); // behavioural, on the starter
		expect(screen.getAllByTestId('question-row')).toHaveLength(1);
		await fireEvent.click(screen.getAllByTestId('filter-pill')[0]);
		await fireEvent.input(screen.getByTestId('search'), { target: { value: 'starter' } });
		expect(screen.getAllByTestId('question-row')).toHaveLength(1);

		const file = new File(
			[JSON.stringify({ title: 'Old', questions: [{ id: 'a', text: 'Imported?' }] })],
			'bank.json',
			{
				type: 'application/json'
			}
		);
		await fireEvent.change(screen.getByTestId('import-input'), { target: { files: [file] } });
		await waitFor(() => expect(h.lib.importQuestions).toHaveBeenCalled());
		expect(await screen.findByText('Imported 1 question.')).toBeTruthy();
	});

	test('?tag= opens the page filtered', async () => {
		h.url = new URL('http://localhost/questions?tag=backend');
		render(Page);
		const items = await screen.findAllByTestId('question-row');
		expect(items).toHaveLength(1);
		expect(items[0].textContent).toContain('My rate limiter?');
		expect(
			screen.getAllByTestId('filter-pill').find((p) => p.getAttribute('aria-pressed') === 'true')
				?.textContent
		).toBe('backend 1');
	});

	test('a tag no question has says so', async () => {
		h.url = new URL('http://localhost/questions?tag=databases');
		render(Page);
		expect((await screen.findByTestId('filter-empty')).textContent).toBe(
			'No questions here are tagged databases.'
		);
	});

	test('"In N interviews" shows once the backend sends used_in; Add to an interview appends', async () => {
		h.lib.listQuestions.mockResolvedValue([
			{ ...rows()[1], used_in: 1 },
			{ ...rows()[0], used_in: 0 }
		]);
		h.lib.listInterviews.mockResolvedValue([
			{ id: 4, title: 'Backend round', question_ids: [2], shared: false },
			{ id: 5, title: 'Behavioural round', question_ids: [], shared: false }
		]);
		render(Page);
		const items = await screen.findAllByTestId('question-row');
		expect(items[0].querySelector('[data-testid="used-in"]')?.textContent).toBe('In 1 interview');
		expect(items[1].querySelector('[data-testid="used-in"]')?.textContent).toBe('Not used yet');
		await fireEvent.click(items[0].querySelector('[data-testid="question-toggle"]')!);
		await fireEvent.click(items[0].querySelector('[data-testid="add-to-interview"]')!);
		const menu = screen.getAllByRole('menuitem');
		expect((menu[0] as HTMLButtonElement).disabled).toBe(true); // already in Backend round
		await fireEvent.click(menu[1]);
		await waitFor(() =>
			expect(h.lib.updateInterview).toHaveBeenCalledWith(5, { question_ids: [2] })
		);
		expect(await screen.findByText('Added to Behavioural round.')).toBeTruthy();
		expect(items[0].querySelector('[data-testid="used-in"]')?.textContent).toBe('In 2 interviews');
	});

	test('AMI-63: the whole library shows, past the 200th question; tag pills and search cover it all', async () => {
		const many = Array.from({ length: 250 }, (_, i) => ({
			id: 1000 + i,
			question: `Starter question ${i + 1}?`,
			key_points: [],
			tags: i === 229 ? ['residency', 'rare-theme'] : ['residency'],
			shared: true
		}));
		h.lib.listQuestions.mockResolvedValue(many);
		render(Page);
		expect(await screen.findByText('Starter question 240?')).toBeTruthy(); // beyond the 200th
		expect(screen.getAllByTestId('question-row')).toHaveLength(250);
		// a tag only the 230th question has
		const pill = screen
			.getAllByTestId('filter-pill')
			.find((p) => p.textContent?.startsWith('rare-theme'));
		await fireEvent.click(pill as HTMLElement);
		await waitFor(() => expect(screen.getAllByTestId('question-row')).toHaveLength(1));
		expect(screen.getByTestId('question-row').textContent).toContain('Starter question 230?');
		// back to All, then search for the 245th
		await fireEvent.click(screen.getAllByTestId('filter-pill')[0]);
		await fireEvent.input(screen.getByTestId('search'), { target: { value: 'question 245?' } });
		await waitFor(() => expect(screen.getAllByTestId('question-row')).toHaveLength(1));
		expect(screen.getByTestId('question-row').textContent).toContain('Starter question 245?');
	});
});
