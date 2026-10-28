import { describe, test, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/svelte';

const h = vi.hoisted(() => ({ lib: {} as Record<string, ReturnType<typeof vi.fn>> }));
vi.mock('../../lib/guard', () => ({ requireAuth: async () => true }));
vi.mock('../../lib/library', async (orig) => ({
	...(await orig<typeof import('../../lib/library')>()),
	library: new Proxy({}, { get: (_t, k: string) => h.lib[k] })
}));

import Page from './+page.svelte';
import { ApiError } from '../../lib/api';

const starter = {
	id: 'starter',
	data: {
		title: 'General',
		criteria: [{ id: 'relevance', name: 'Relevance', weight: 2, description: 'd' }]
	},
	created_at: '',
	shared: true
};
const mine = {
	id: 'mine',
	data: { title: 'Mine', criteria: [{ id: 'depth', name: 'Depth', weight: 1, description: 'd' }] },
	created_at: '',
	shared: false
};

describe('/rubrics', () => {
	beforeEach(() => {
		h.lib = {
			listRubrics: vi.fn(async () => [starter, mine]),
			listInterviews: vi.fn(async () => [
				{ id: 3, title: 'Backend round', rubric_id: 'mine', shared: false },
				{ id: 4, title: 'Team lead screen', rubric_id: 'mine', shared: false }
			]),
			createRubric: vi.fn(async (r) => ({ id: 'new', data: r, created_at: '', shared: false })),
			updateRubric: vi.fn(async (id, r) => ({ id, data: r, created_at: '', shared: false })),
			deleteRubric: vi.fn(async () => undefined)
		};
		vi.spyOn(window, 'confirm').mockReturnValue(true);
	});

	test('the list shows each rubric with its criteria and interviews; the first one opens', async () => {
		render(Page);
		const rows = await screen.findAllByTestId('item-row');
		expect(rows.map((r) => r.textContent)).toEqual([
			expect.stringContaining('1 criteria · 2 interviews'),
			expect.stringContaining('1 criteria · 0 interviews')
		]);
		expect((screen.getByTestId('rubric-title') as HTMLInputElement).value).toBe('Mine');
		expect(screen.getByText('Used by Backend round and Team lead screen')).toBeTruthy();
	});

	test('a starter rubric is read-only; Duplicate to edit makes a draft that saves as new', async () => {
		render(Page);
		const rows = await screen.findAllByTestId('item-row');
		await fireEvent.click(rows[1]);
		expect(screen.queryByTestId('rubric-title')).toBeNull();
		expect(screen.queryByTestId('save-rubric')).toBeNull();
		await fireEvent.click(screen.getByTestId('duplicate'));
		const title = (await screen.findByTestId('rubric-title')) as HTMLInputElement;
		expect(title.value).toBe('General (copy)');
		await fireEvent.click(screen.getByText('Add criterion'));
		const names = screen.getAllByTestId('criterion-name');
		await fireEvent.input(names[1], { target: { value: 'Structure' } });
		await fireEvent.input(screen.getAllByTestId('criterion-description')[1], {
			target: { value: 'S→A→R' }
		});
		// shares follow the weights live: 2 and 1 → 67% and 33%
		expect(screen.getAllByTestId('criterion-share').map((e) => e.textContent)).toEqual([
			'67%',
			'33%'
		]);
		await fireEvent.click(screen.getByTestId('save-rubric'));
		await waitFor(() => expect(h.lib.createRubric).toHaveBeenCalled());
		expect(h.lib.createRubric.mock.calls[0][0]).toEqual({
			title: 'General (copy)',
			criteria: [
				{ id: 'relevance', name: 'Relevance', weight: 2, description: 'd' },
				{ id: 'structure', name: 'Structure', weight: 1, description: 'S→A→R' }
			]
		});
	});

	test('weights step with − and +; saving PATCHes; a rubric in use cannot be deleted', async () => {
		h.lib.deleteRubric.mockRejectedValue(
			new ApiError(409, 'rubric_in_use', { detail: 'rubric_in_use', interviews: [3] })
		);
		render(Page);
		await screen.findByTestId('rubric-editor');
		await fireEvent.click(screen.getByTestId('delete-button'));
		expect(await screen.findByText(/Used by an interview/)).toBeTruthy();
		await fireEvent.click(screen.getByTestId('weight-up'));
		await fireEvent.click(screen.getByTestId('weight-up'));
		expect(screen.getByTestId('criterion-weight').textContent).toBe('3');
		expect(screen.getByTestId('how-scored').textContent).toContain('4 on Depth gives 4.0 overall');
		await fireEvent.click(screen.getByTestId('save-rubric'));
		await waitFor(() => expect(h.lib.updateRubric).toHaveBeenCalled());
		expect(h.lib.updateRubric.mock.calls[0][0]).toBe('mine');
		expect(h.lib.updateRubric.mock.calls[0][1].criteria[0].weight).toBe(3);
	});
});
