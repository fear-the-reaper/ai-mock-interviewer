import { describe, test, expect, vi, beforeEach } from 'vitest';
import { render, screen, within, fireEvent, waitFor } from '@testing-library/svelte';

const h = vi.hoisted(() => ({
	lib: {} as Record<string, ReturnType<typeof vi.fn>>,
	url: new URL('http://localhost/interviews')
}));
vi.mock('../../lib/guard', () => ({ requireAuth: async () => true }));
vi.mock('$app/state', () => ({
	page: {
		get url() {
			return h.url;
		}
	}
}));
vi.mock('$app/paths', () => ({
	resolve: (p: string, params?: Record<string, string>) =>
		params ? p.replace(/\[(\w+)\]/g, (_m, k: string) => params[k]) : p
}));
vi.mock('../../lib/library', async (orig) => ({
	...(await orig<typeof import('../../lib/library')>()),
	library: new Proxy({}, { get: (_t, k: string) => h.lib[k] })
}));

import Page from './+page.svelte';

const row = (id: number, title: string, tags: string[], shared = true) => ({
	id,
	title,
	interviewer_persona: '',
	question_ids: [1, 2, 3, 4, 5, 6],
	rubric_id: 'r',
	tags,
	shared,
	attempts: 0,
	best_score: null
});
const T = ['residency', 'img', 'img-residency-template'];
// newest first, as the API lists them; the template's four are the oldest and come last
const LIST = [
	row(1, 'My backend round', ['backend'], false),
	row(2, 'General interview', []),
	row(3, 'Residency: core interview', ['residency', 'pd-interview']),
	row(13, 'IMG Residency Template: chair interview', [...T, 'chair-interview']),
	row(11, 'IMG Residency Template: resident interview', [...T, 'resident-interview']),
	row(12, 'IMG Residency Template: faculty interview', [...T, 'faculty-interview']),
	row(10, 'IMG Residency Template: PD interview', [...T, 'pd-interview'])
];

describe('/interviews (AMI-64)', () => {
	beforeEach(() => {
		h.url = new URL('http://localhost/interviews');
		h.lib = {
			listInterviews: vi.fn(async () => LIST),
			listSessions: vi.fn(async () => [])
		};
	});

	test('the IMG Residency Template is one group at the top, PD, resident, faculty, chair', async () => {
		render(Page);
		const group = await screen.findByTestId('template-group');
		expect(within(group).getByRole('heading', { level: 2 }).textContent).toBe(
			'IMG Residency Template'
		);
		expect(group.textContent).toContain(
			'A full IMG interview day: program director, residents, faculty and chair'
		);
		const titles = within(group)
			.getAllByTestId('interview-link')
			.map((a) => a.textContent);
		expect(titles).toEqual([
			'IMG Residency Template: PD interview',
			'IMG Residency Template: resident interview',
			'IMG Residency Template: faculty interview',
			'IMG Residency Template: chair interview'
		]);
		// each starts normally, from its own page
		expect(within(group).getAllByTestId('interview-link')[0].getAttribute('href')).toBe(
			'/interviews/10'
		);
		// not listed a second time below
		const all = screen.getAllByTestId('interview-link').map((a) => a.textContent);
		expect(all.filter((t) => t?.startsWith('IMG Residency Template'))).toHaveLength(4);
		expect(all.slice(4)).toEqual([
			'My backend round',
			'General interview',
			'Residency: core interview'
		]);
		// the group is first on the page
		expect(screen.getAllByTestId('interview-row')[0].textContent).toContain(
			'IMG Residency Template: PD interview'
		);
	});

	test('tag pills read as labels; the template pill is left out inside its group', async () => {
		render(Page);
		const group = await screen.findByTestId('template-group');
		const pdRow = within(group).getAllByTestId('interview-row')[0];
		const pills = within(pdRow)
			.getAllByTestId('row-tag')
			.map((b) => b.textContent);
		expect(pills).toEqual(['residency', 'img', 'PD interview']);
		const filters = screen
			.getAllByTestId('filter-pill')
			.map((b) => b.textContent?.replace(/\s+\d+$/, ''));
		expect(filters).toContain('IMG Residency Template');
		expect(filters).toContain('PD interview');
		expect(filters).not.toContain('pd-interview');
	});

	test('filtering keeps the group only when its interviews match', async () => {
		render(Page);
		await screen.findByTestId('template-group');
		const chair = screen
			.getAllByTestId('filter-pill')
			.find((b) => b.textContent?.startsWith('Chair interview'));
		await fireEvent.click(chair as HTMLElement);
		await waitFor(() => expect(screen.getAllByTestId('interview-row')).toHaveLength(1));
		expect(
			within(screen.getByTestId('template-group')).getByTestId('interview-link').textContent
		).toBe('IMG Residency Template: chair interview');
		const backend = screen
			.getAllByTestId('filter-pill')
			.find((b) => b.textContent?.startsWith('backend'));
		await fireEvent.click(backend as HTMLElement);
		await waitFor(() => expect(screen.queryByTestId('template-group')).toBeNull());
		expect(screen.getAllByTestId('interview-link').map((a) => a.textContent)).toEqual([
			'My backend round'
		]);
	});

	test('AMI-66: the group heading opens the template page; a user’s own copy stays out of the group', async () => {
		h.lib.listInterviews.mockResolvedValue([
			...LIST,
			{ ...row(20, 'IMG Residency Template: PD interview (copy)', [...T, 'pd-interview'], false) }
		]);
		render(Page);
		const link = await screen.findByTestId('template-link');
		expect(link.getAttribute('href')).toBe('/templates/img-residency');
		expect(link.textContent).toContain('IMG Residency Template');
		expect(link.textContent).toContain('View template');
		const group = screen.getByTestId('template-group');
		expect(within(group).getAllByTestId('interview-link')).toHaveLength(4);
		expect(screen.getAllByTestId('interview-link').map((a) => a.textContent)).toContain(
			'IMG Residency Template: PD interview (copy)'
		);
	});
});
