import { describe, test, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/svelte';

const h = vi.hoisted(() => ({
	lib: {} as Record<string, ReturnType<typeof vi.fn>>,
	goto: vi.fn(),
	saveFullName: vi.fn(async () => {})
}));
vi.mock('../../../lib/guard', () => ({ requireAuth: async () => true }));
vi.mock('$app/navigation', () => ({ goto: h.goto }));
vi.mock('$app/state', () => ({
	page: { params: { id: '7' }, url: new URL('http://localhost/interviews/7') }
}));
vi.mock('$app/paths', () => ({
	resolve: (p: string, params?: Record<string, string>) =>
		params ? p.replace('[id]', params.id) : p
}));
vi.mock('../../../lib/profile', async (orig) => ({
	...(await orig<typeof import('../../../lib/profile')>()),
	saveFullName: h.saveFullName
}));
vi.mock('../../../lib/library', async (orig) => ({
	...(await orig<typeof import('../../../lib/library')>()),
	library: new Proxy({}, { get: (_t, k: string) => h.lib[k] })
}));

import Page from './+page.svelte';
import { ApiError } from '../../../lib/api';

const detail = (shared = false) => ({
	id: 7,
	title: 'General interview',
	interviewer_persona: 'Maya, a warm hiring manager.',
	question_ids: [1],
	rubric_id: 'r',
	rubric_title: 'General rubric',
	tags: ['behavioural'],
	shared,
	questions: [
		{ id: 1, question: 'A challenge?', key_points: [], tags: ['behavioural'], shared: true }
	]
});

describe('/interviews/[id]', () => {
	beforeEach(() => {
		h.goto.mockReset();
		h.lib = {
			getInterview: vi.fn(async () => detail()),
			listQuestions: vi.fn(async () => detail().questions),
			listRubrics: vi.fn(async () => [
				{ id: 'r', data: { title: 'General rubric', criteria: [] }, created_at: '', shared: true }
			]),
			updateInterview: vi.fn(async (_id, i) => ({ id: 7, ...i })),
			startSession: vi.fn(async () => ({ id: 's-1' })),
			createInterview: vi.fn(async () => ({ id: 8 })),
			deleteInterview: vi.fn(async () => undefined)
		};
	});

	test('the page is the editor: persona and questions; Start session opens the room', async () => {
		render(Page);
		expect(((await screen.findByTestId('persona')) as HTMLTextAreaElement).value).toContain('Maya');
		expect(screen.getByTestId('chosen-questions').textContent).toContain('A challenge?');
		// a tag on a question opens the Questions page filtered by it
		expect(screen.getByRole('link', { name: 'behavioural' }).getAttribute('href')).toBe(
			'/questions?tag=behavioural'
		);
		await fireEvent.click(screen.getByTestId('start-session'));
		await waitFor(() => expect(h.goto).toHaveBeenCalledWith('/sessions/s-1/room'));
		expect(h.lib.startSession).toHaveBeenCalledWith(7);
	});

	test('profile_required goes to Complete your profile; name_required asks for the name', async () => {
		h.lib.startSession.mockRejectedValueOnce(new ApiError(422, 'profile_required'));
		render(Page);
		await fireEvent.click(await screen.findByTestId('start-session'));
		await waitFor(() =>
			expect(h.goto).toHaveBeenCalledWith('/profile/complete?next=%2Finterviews%2F7')
		);

		h.lib.startSession.mockRejectedValueOnce(new ApiError(422, 'name_required'));
		await fireEvent.click(screen.getByTestId('start-session'));
		const name = await screen.findByTestId('profile-name');
		expect((screen.getByTestId('start-session') as HTMLButtonElement).disabled).toBe(true);
		await fireEvent.input(name, { target: { value: 'Hussain Khan' } });
		await fireEvent.click(screen.getByTestId('start-session'));
		await waitFor(() => expect(h.saveFullName).toHaveBeenCalledWith('Hussain Khan'));
		await waitFor(() => expect(h.goto).toHaveBeenCalledWith('/sessions/s-1/room'));
	});

	test('unsaved edits are saved before Start session', async () => {
		render(Page);
		const title = (await screen.findByTestId('interview-title')) as HTMLInputElement;
		await fireEvent.input(title, { target: { value: 'General round' } });
		await fireEvent.click(screen.getByTestId('start-session'));
		await waitFor(() => expect(h.goto).toHaveBeenCalledWith('/sessions/s-1/room'));
		expect(h.lib.updateInterview).toHaveBeenCalledWith(
			7,
			expect.objectContaining({ title: 'General round' })
		);
	});

	test('a starter interview is read-only and can be duplicated, which opens the copy', async () => {
		h.lib.getInterview.mockResolvedValue(detail(true));
		render(Page);
		await screen.findByTestId('interview-page');
		expect(screen.getByTestId('builder-notice').textContent).toContain('can’t be changed');
		expect(screen.queryByTestId('save-interview')).toBeNull();
		expect(screen.queryByTestId('delete-button')).toBeNull();
		await fireEvent.click(screen.getByTestId('duplicate'));
		await waitFor(() => expect(h.goto).toHaveBeenCalledWith('/interviews/8'));
		expect(h.lib.createInterview.mock.calls[0][0]).toMatchObject({
			title: 'General interview (copy)',
			question_ids: [1],
			rubric_id: 'r'
		});
	});
});
