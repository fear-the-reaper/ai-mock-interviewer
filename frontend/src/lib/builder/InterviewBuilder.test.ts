import { describe, test, expect, vi } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/svelte';
import InterviewBuilder from './InterviewBuilder.svelte';
import { EXAMPLE_PERSONAS } from '../builder';
import { ApiError } from '../api';

type Q = { question: string; key_points: string[]; tags: string[] };
/** The library with writes: new rows get ids from 100 up, edits return the merged row. */
const writable = () => {
	let next = 100;
	return {
		...lib(),
		createQuestion: vi.fn(async (q: Q) => ({ id: next++, shared: false, ...q })),
		updateQuestion: vi.fn(async (id: number, q: Q) => ({ id, shared: false, ...q }))
	};
};
const own = (ids: number[]) => ({
	title: 'Mine',
	interviewer_persona: '',
	question_ids: ids,
	rubric_id: 'starter-r',
	tags: []
});

const lib = () => ({
	listQuestions: vi.fn(async () => [
		{
			id: 1,
			question: 'Tell me about a challenge.',
			key_points: [],
			tags: ['behavioural'],
			shared: true
		},
		{ id: 2, question: 'Design a rate limiter.', key_points: [], tags: ['backend'], shared: false },
		{ id: 3, question: 'A mistake you made.', key_points: [], tags: ['behavioural'], shared: false }
	]),
	listRubrics: vi.fn(async () => [
		{
			id: 'starter-r',
			data: { title: 'General', criteria: [{ id: 'a', name: 'A', weight: 1, description: 'd' }] },
			created_at: '',
			shared: true
		}
	])
});

describe('InterviewBuilder', () => {
	test('persona first, pick and reorder questions, starter rubric preselected, save in order', async () => {
		const onSave = vi.fn<(...a: unknown[]) => Promise<void>>(async () => {});
		render(InterviewBuilder, { library: lib() as never, onSave });
		await screen.findByTestId('interview-builder');
		expect(screen.getByTestId('persona-field').textContent).toContain(
			'Who is interviewing: name, role, company, tone.'
		);
		expect((screen.getByTestId('rubric-select') as HTMLSelectElement).value).toBe('starter-r');

		await fireEvent.click(screen.getByTestId('save-interview'));
		expect(screen.getByText('Give the interview a title.')).toBeTruthy();
		expect(screen.getByText('Add at least one question.')).toBeTruthy();
		expect(onSave).not.toHaveBeenCalled();

		await fireEvent.input(screen.getByTestId('interview-title'), {
			target: { value: ' General round ' }
		});
		await fireEvent.click(screen.getAllByTestId('persona-example')[0]);
		expect((screen.getByTestId('persona') as HTMLTextAreaElement).value).toBe(
			EXAMPLE_PERSONAS[0].text
		);

		// Add from library: own questions are listed before starters
		await fireEvent.click(screen.getByTestId('toggle-library'));
		expect(screen.getAllByTestId('library-question').map((li) => li.textContent)).toEqual([
			expect.stringContaining('rate limiter'),
			expect.stringContaining('A mistake'),
			expect.stringContaining('challenge')
		]);
		const lib1 = screen.getAllByTestId('library-question');
		await fireEvent.click(lib1[2]); // the challenge (starter)
		await fireEvent.click(screen.getAllByTestId('library-question')[1]); // a mistake
		expect(screen.getAllByTestId('chosen-question')).toHaveLength(2);
		// reorder from the keyboard: the second question's handle, arrow up
		await fireEvent.keyDown(screen.getAllByTestId('reorder')[1], { key: 'ArrowUp' });
		expect(screen.getByTestId('question-count').textContent).toContain('2 of 15');

		await fireEvent.click(screen.getByTestId('save-interview'));
		await waitFor(() => expect(onSave).toHaveBeenCalled());
		expect(onSave.mock.calls[0][0]).toEqual({
			title: 'General round',
			interviewer_persona: EXAMPLE_PERSONAS[0].text,
			question_ids: [3, 1],
			rubric_id: 'starter-r',
			tags: []
		});
	});

	test('editing starts from the saved interview', async () => {
		render(InterviewBuilder, {
			library: lib() as never,
			initial: {
				title: 'Mine',
				interviewer_persona: 'Sam.',
				question_ids: [3, 2],
				rubric_id: 'starter-r',
				tags: ['x']
			},
			onSave: vi.fn()
		});
		await screen.findByTestId('interview-builder');
		expect(screen.getAllByTestId('chosen-question').map((li) => li.textContent)).toEqual([
			expect.stringContaining('A mistake'),
			expect.stringContaining('rate limiter')
		]);
		expect(screen.getByTestId('tag-chip').textContent).toContain('x');
	});

	test('new interview: write a question inline, it is appended, the form stays open for another', async () => {
		const l = writable();
		const onSave = vi.fn<(...a: unknown[]) => Promise<void>>(async () => {});
		render(InterviewBuilder, { library: l as never, onSave });
		await screen.findByTestId('interview-builder');
		await fireEvent.click(screen.getByTestId('add-new-question'));
		const form = screen.getByTestId('new-question-form');

		// validation is inline and nothing is sent
		await fireEvent.click(screen.getByTestId('save-question'));
		expect(form.textContent).toContain('Write the question.');
		expect(l.createQuestion).not.toHaveBeenCalled();

		await fireEvent.input(screen.getByTestId('question-text'), {
			target: { value: ' How do you test a flaky service? ' }
		});
		await fireEvent.input(screen.getByTestId('key-point'), { target: { value: 'contract tests' } });
		await fireEvent.click(screen.getByTestId('save-question'));
		await waitFor(() =>
			expect(l.createQuestion).toHaveBeenCalledWith({
				question: 'How do you test a flaky service?',
				key_points: ['contract tests'],
				tags: []
			})
		);
		await waitFor(() => expect(screen.getAllByTestId('chosen-question')).toHaveLength(1));
		expect(screen.getAllByTestId('chosen-question')[0].textContent).toContain('flaky service');
		expect(screen.getByTestId('add-notice').textContent).toBe('Added as question 1.');
		// ready for the next one: still open, empty
		expect((screen.getByTestId('question-text') as HTMLTextAreaElement).value).toBe('');

		// Escape closes it
		await fireEvent.keyDown(screen.getByTestId('question-text'), { key: 'Escape' });
		expect(screen.queryByTestId('new-question-form')).toBeNull();
		expect(screen.getByTestId('add-new-question')).toBeTruthy();

		await fireEvent.input(screen.getByTestId('interview-title'), { target: { value: 'Round' } });
		await fireEvent.click(screen.getByTestId('save-interview'));
		await waitFor(() => expect(onSave).toHaveBeenCalled());
		expect((onSave.mock.calls[0][0] as { question_ids: number[] }).question_ids).toEqual([100]);
	});

	test('editing an interview whose questions are all chosen: say so, then add one inline', async () => {
		const l = writable();
		render(InterviewBuilder, { library: l as never, initial: own([2, 3, 1]), onSave: vi.fn() });
		await screen.findByTestId('interview-builder');
		await fireEvent.click(screen.getByTestId('toggle-library'));
		const all = await screen.findByTestId('library-all-added');
		expect(all.textContent).toContain('All your questions are already in this interview.');
		expect(screen.queryByText('No questions match.')).toBeNull();

		await fireEvent.click(screen.getByTestId('add-new-question'));
		await fireEvent.input(screen.getByTestId('question-text'), {
			target: { value: 'Walk me through a launch you led.' }
		});
		await fireEvent.click(screen.getByTestId('save-question'));
		await waitFor(() => expect(screen.getAllByTestId('chosen-question')).toHaveLength(4));
		expect(screen.getAllByTestId('chosen-question')[3].textContent).toContain('a launch you led');

		// Cancel closes it too
		await fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
		expect(screen.queryByTestId('new-question-form')).toBeNull();
	});

	test('a backend error while adding shows inline and keeps what was typed', async () => {
		const l = writable();
		l.createQuestion.mockRejectedValueOnce(
			new ApiError(422, 'Unprocessable Entity', {
				detail: [{ msg: 'Value error, question must be 1-500 characters' }]
			})
		);
		render(InterviewBuilder, { library: l as never, onSave: vi.fn() });
		await screen.findByTestId('interview-builder');
		await fireEvent.click(screen.getByTestId('add-new-question'));
		await fireEvent.input(screen.getByTestId('question-text'), { target: { value: 'Why us?' } });
		await fireEvent.click(screen.getByTestId('save-question'));
		expect((await screen.findByRole('alert')).textContent).toContain(
			'question must be 1-500 characters'
		);
		expect((screen.getByTestId('question-text') as HTMLTextAreaElement).value).toBe('Why us?');
		expect(screen.queryAllByTestId('chosen-question')).toHaveLength(0);
	});

	test('edit a chosen question in place; a starter is copied and swapped in first', async () => {
		const l = writable();
		const onSave = vi.fn<(...a: unknown[]) => Promise<void>>(async () => {});
		render(InterviewBuilder, { library: l as never, initial: own([3, 1]), onSave });
		await screen.findByTestId('interview-builder');
		const rows = screen.getAllByTestId('chosen-question');
		expect(rows[1].querySelector('[data-testid="edit-chosen"]')).toBeNull(); // starter

		await fireEvent.click(rows[0].querySelector('[data-testid="edit-chosen"]')!);
		const text = screen.getByTestId('question-text') as HTMLTextAreaElement;
		expect(text.value).toBe('A mistake you made.');
		await fireEvent.input(text, { target: { value: 'A mistake you made, and the fix.' } });
		await fireEvent.click(screen.getByTestId('save-question'));
		await waitFor(() =>
			expect(l.updateQuestion).toHaveBeenCalledWith(3, {
				question: 'A mistake you made, and the fix.',
				key_points: [],
				tags: ['behavioural']
			})
		);
		await waitFor(() => expect(screen.queryByTestId('edit-question-form')).toBeNull());
		expect(screen.getAllByTestId('chosen-question')[0].textContent).toContain('and the fix');

		await fireEvent.click(screen.getByTestId('duplicate-chosen'));
		await waitFor(() =>
			expect(l.createQuestion).toHaveBeenCalledWith({
				question: 'Tell me about a challenge.',
				key_points: [],
				tags: ['behavioural']
			})
		);
		// the copy takes the starter's place and opens for editing
		expect(await screen.findByTestId('edit-question-form')).toBeTruthy();
		await fireEvent.input(screen.getByTestId('interview-title'), { target: { value: 'Mine' } });
		await fireEvent.click(screen.getByTestId('save-interview'));
		await waitFor(() => expect(onSave).toHaveBeenCalled());
		expect((onSave.mock.calls[0][0] as { question_ids: number[] }).question_ids).toEqual([3, 100]);
	});

	test('the library lists only questions not yet in this interview', async () => {
		render(InterviewBuilder, { library: lib() as never, initial: own([2]), onSave: vi.fn() });
		await screen.findByTestId('interview-builder');
		await fireEvent.click(screen.getByTestId('toggle-library'));
		expect(screen.queryByTestId('library-no-match')).toBeNull();
		expect(screen.queryByTestId('library-all-added')).toBeNull();
		expect(screen.getAllByTestId('library-question').map((b) => b.textContent)).not.toContain(
			expect.stringContaining('rate limiter')
		);
	});

	test('a tag suggestion list takes the first Escape, the form the second', async () => {
		render(InterviewBuilder, { library: writable() as never, onSave: vi.fn() });
		await screen.findByTestId('interview-builder');
		await fireEvent.click(screen.getByTestId('add-new-question'));
		const form = screen.getByTestId('new-question-form');
		const tagInput = form.querySelector<HTMLInputElement>('[data-testid="tag-input"]')!;
		await fireEvent.focus(tagInput);
		expect(screen.getByTestId('tag-suggestions')).toBeTruthy();
		await fireEvent.keyDown(tagInput, { key: 'Escape' });
		expect(screen.queryByTestId('tag-suggestions')).toBeNull();
		expect(screen.getByTestId('new-question-form')).toBeTruthy();
		await fireEvent.keyDown(tagInput, { key: 'Escape' });
		expect(screen.queryByTestId('new-question-form')).toBeNull();
	});

	test('AMI-63: the library panel holds the whole library in its own scrolling list; search reaches past the 200th', async () => {
		const many = Array.from({ length: 250 }, (_, i) => ({
			id: 500 + i,
			question: `Library question ${i + 1}.`,
			key_points: [],
			tags: ['residency'],
			shared: true
		}));
		const l = lib();
		l.listQuestions.mockResolvedValue(many);
		render(InterviewBuilder, { library: l as never, onSave: vi.fn() });
		await fireEvent.click(await screen.findByTestId('toggle-library'));
		expect(screen.getAllByTestId('library-question')).toHaveLength(250);
		expect(
			screen.getByTestId('library-list').contains(screen.getAllByTestId('library-question')[249])
		).toBe(true);
		expect(screen.getByTestId('library-count').textContent).toContain('· 250');
		await fireEvent.input(screen.getByTestId('library-search'), {
			target: { value: 'question 240.' }
		});
		await waitFor(() => expect(screen.getAllByTestId('library-question')).toHaveLength(1));
		expect(screen.getByTestId('library-count').textContent).toContain('· 1 of 250');
		await fireEvent.click(screen.getByTestId('library-question'));
		expect(screen.getAllByTestId('chosen-question')[0].textContent).toContain(
			'Library question 240.'
		);
	});
});
