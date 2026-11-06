import { describe, test, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/svelte';

const h = vi.hoisted(() => ({
	lib: {} as Record<string, ReturnType<typeof vi.fn>>,
	start: vi.fn(),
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
// the shared start code (AMI-66), spied on but real
vi.mock('../../../lib/start', async (orig) => {
	const real = await orig<typeof import('../../../lib/start')>();
	h.start.mockImplementation(real.startInterview);
	return { ...real, startInterview: h.start };
});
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

	test('AMI-64: an interview with a type shows the questions to ask; one without shows none', async () => {
		h.lib.listAskQuestions = vi.fn(async () => [
			{ id: 1, text: 'What makes a resident thrive here?', who: ['pd-interview'] },
			{ id: 2, text: 'How is feedback given?', who: ['pd-interview', 'faculty-interview'] }
		]);
		h.lib.getInterview.mockResolvedValue({
			...detail(true),
			title: 'IMG Residency Template: PD interview',
			tags: ['residency', 'img', 'img-residency-template', 'pd-interview']
		});
		render(Page);
		const box = await screen.findByTestId('ask-questions');
		expect(h.lib.listAskQuestions).toHaveBeenCalledWith('pd-interview');
		expect(box.textContent).toContain('Questions you could ask the program director');
		expect(screen.getAllByTestId('ask-question')).toHaveLength(2);
		expect(screen.getByTestId('start-session')).toBeTruthy(); // it still starts normally
	});

	test('AMI-64: General has no interview type, so no ask list and no call', async () => {
		h.lib.listAskQuestions = vi.fn(async () => []);
		render(Page);
		await screen.findByTestId('persona');
		expect(h.lib.listAskQuestions).not.toHaveBeenCalled();
		expect(screen.queryByTestId('ask-questions')).toBeNull();
	});

	test('AMI-66: a template interview’s breadcrumb goes through the template; Start uses the shared code', async () => {
		h.lib.listAskQuestions = vi.fn(async () => []);
		h.lib.getInterview.mockResolvedValue({
			...detail(true),
			title: 'IMG Residency Template: chair interview',
			tags: ['residency', 'img', 'img-residency-template', 'chair-interview']
		});
		render(Page);
		const parent = await screen.findByTestId('crumb-parent');
		expect(parent.getAttribute('href')).toBe('/templates/img-residency');
		const crumb = parent.closest('nav');
		expect(crumb?.textContent?.replace(/\s+/g, ' ').trim()).toBe(
			'Interviews / IMG Residency Template / IMG Residency Template: chair interview'
		);
		await fireEvent.click(screen.getByTestId('start-session'));
		await waitFor(() => expect(h.goto).toHaveBeenCalledWith('/sessions/s-1/room'));
		expect(h.start).toHaveBeenCalledWith(7, { fullName: null, returnTo: '/interviews/7' });
	});

	test('AMI-66: an own copy of a template interview has the plain breadcrumb', async () => {
		h.lib.listAskQuestions = vi.fn(async () => []);
		h.lib.getInterview.mockResolvedValue({
			...detail(false),
			tags: ['residency', 'img-residency-template', 'pd-interview']
		});
		render(Page);
		await screen.findByTestId('persona');
		expect(screen.queryByTestId('crumb-parent')).toBeNull();
	});
});
