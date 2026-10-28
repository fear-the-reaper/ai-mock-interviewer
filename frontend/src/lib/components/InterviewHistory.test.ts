import { describe, test, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/svelte';

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('../api', () => ({
	api: { get },
	ApiError: class ApiError extends Error {
		constructor(
			public status: number,
			public detail: string
		) {
			super(detail);
		}
	}
}));
vi.mock('$app/paths', () => ({
	resolve: (p: string, params?: Record<string, string>) =>
		params ? p.replace('[id]', params.id) : p
}));

import InterviewHistory from './InterviewHistory.svelte';
import type { InterviewListRow } from '../types';

const row = (
	id: string,
	status: InterviewListRow['status'],
	day: number,
	score?: number | null
) => ({
	id,
	status,
	title: `Interview ${id}`,
	started_at: `2026-10-${String(day).padStart(2, '0')}T10:00:00Z`,
	ended_at: null,
	overall_score: score ?? null
});

describe('InterviewHistory', () => {
	beforeEach(() => get.mockReset());

	test('lists rows newest first with status, score and report links, then pages with before', async () => {
		get.mockResolvedValueOnce([row('a', 'COMPLETE', 23, 3.4), row('b', 'IN_PROGRESS', 22)]);
		get.mockResolvedValueOnce([row('c', 'CANCELLED', 21)]);
		render(InterviewHistory, { pageSize: 2 });
		const rows = await screen.findAllByTestId('history-row');
		expect(get).toHaveBeenCalledWith('/sessions?limit=2');
		expect(rows.map((r) => r.textContent)).toEqual([
			expect.stringContaining('Interview a'),
			expect.stringContaining('Interview b')
		]);
		expect(rows[0].textContent).toContain('Complete');
		expect(rows[0].querySelector('[data-testid="history-score"]')?.textContent).toBe('3.4');
		expect(rows[1].querySelector('[data-testid="history-score"]')?.textContent).toBe('–');
		expect(rows[0].querySelector('a')?.getAttribute('href')).toBe('/sessions/a/report');
		expect(rows[1].querySelector('a')).toBeNull();
		expect(rows[1].textContent).toContain('In progress');
		expect(screen.getByRole('heading', { name: 'Recent sessions' })).toBeTruthy();

		await fireEvent.click(screen.getByTestId('load-more'));
		await waitFor(() => expect(screen.getAllByTestId('history-row')).toHaveLength(3));
		expect(get).toHaveBeenLastCalledWith('/sessions?limit=2&before=2026-10-22T10%3A00%3A00Z');
		expect(screen.getAllByTestId('history-link').at(-1)?.getAttribute('href')).toBe(
			'/sessions/c/report'
		);
		expect(screen.queryByTestId('load-more')).toBeNull();
	});

	test('empty state says how to start', async () => {
		get.mockResolvedValueOnce([]);
		render(InterviewHistory);
		const empty = await screen.findByTestId('history-empty');
		expect(empty.textContent).toContain('No sessions yet');
		expect(screen.queryByTestId('load-more')).toBeNull();
	});

	test('a load error is shown with a retry', async () => {
		const { ApiError } = await import('../api');
		get.mockRejectedValueOnce(new ApiError(503, 'database not configured'));
		get.mockResolvedValueOnce([row('a', 'ABORTED', 23)]);
		render(InterviewHistory);
		expect((await screen.findByTestId('history-error')).textContent).toContain(
			'database not configured'
		);
		await fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
		expect((await screen.findAllByTestId('history-row'))[0].textContent).toContain('Ended early');
	});

	test('for one interview it lists only that interview', async () => {
		get.mockResolvedValueOnce([]);
		render(InterviewHistory, { interviewId: 7, heading: 'Your attempts' });
		expect((await screen.findByTestId('history-empty')).textContent).toContain(
			'You haven’t taken this interview yet.'
		);
		expect(get).toHaveBeenCalledWith('/sessions?limit=20&interview_id=7');
		expect(screen.getByRole('heading', { name: 'Your attempts' })).toBeTruthy();
	});
});
