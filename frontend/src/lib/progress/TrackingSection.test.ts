import { describe, test, expect } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/svelte';
import TrackingSection from './TrackingSection.svelte';
import type { Tracking, TrackingThread } from '../types';

const s = (id: string, day: number, score: number | null, title: string, current = false) => ({
	session_id: id,
	ended_at: `2026-10-${day}T10:00:00Z`,
	interview_id: 1,
	title,
	overall_score: score,
	current
});
const th = (id: string, area: string, detail: string, ids: string[]): TrackingThread => ({
	id,
	area,
	status: 'open',
	detail,
	evidence: null,
	seen: ids.length,
	of: 4,
	interviews: 1,
	session_ids: ids,
	improvement_index: null,
	first_seen: '',
	last_seen: ''
});
const tracking: Tracking = {
	sessions_compared: 3,
	interviews_compared: 2,
	timeline: [
		s('a', 22, 2.6, 'General interview'),
		s('b', 23, 2.9, 'Backend engineer, final round'),
		s('c', 24, 3.1, 'Behavioural warm-up'),
		s('d', 25, 3.4, 'General interview', true)
	],
	improved: [th('r', 'Answer the question asked', 'Resolved. Last came up on 23 Oct.', ['a', 'b'])],
	not_improved: [
		th('o', 'Finish with a result', 'Came up in 3 of 4 sessions. See area 1 below.', [
			'a',
			'c',
			'd'
		])
	],
	new: []
};

describe('TrackingSection', () => {
	test('the comparison, the score line with this session highlighted, the summary, the groups', () => {
		render(TrackingSection, { tracking, summary: 'Your best session so far.' });
		expect(screen.getByTestId('tracking-compared').textContent).toBe(
			'This evaluation compared today with all 3 of your earlier sessions, across 2 interviews.'
		);
		expect(screen.getAllByTestId('point')).toHaveLength(3);
		expect(screen.getByTestId('current-point').getAttribute('r')).toBe('6');
		expect(screen.getByTestId('progress-text').textContent).toBe('Your best session so far.');
		const groups = screen.getAllByTestId('tracking-group');
		expect(
			groups.map((g) => g.querySelector('h3')?.textContent?.replace(/\s+/g, ' ').trim())
		).toEqual(['Improved 1', 'Not improved yet 1']);
		const dots = screen.getAllByTestId('tracking-dots');
		expect(dots[1].getAttribute('aria-label')).toBe('Came up in 3 of 4 sessions');
		expect([...dots[1].querySelectorAll('span')].map((d) => d.classList.contains('on'))).toEqual([
			true,
			false,
			true,
			true
		]);
		expect(screen.getByText(/A filled dot means the area came up/)).toBeTruthy();
		expect(screen.getByTestId('tracking-table').querySelectorAll('tbody tr')).toHaveLength(4);
	});

	test('hover or focus on a point shows its interview, date and score', async () => {
		render(TrackingSection, { tracking });
		const hits = screen.getAllByTestId('chart-hit');
		expect(hits).toHaveLength(4);
		await fireEvent.focus(hits[1]);
		const tip = screen.getByTestId('chart-tooltip').textContent ?? '';
		expect(tip).toContain('23 Oct');
		expect(tip).toContain('Backend engineer, final round');
		expect(tip).toContain('2.9');
		await fireEvent.blur(hits[1]);
		expect(screen.queryByTestId('chart-tooltip')).toBeNull();
		await fireEvent.mouseEnter(hits[3]);
		expect(screen.getByTestId('chart-tooltip').textContent).toContain('(this session)');
		expect(hits[3].getAttribute('aria-label')).toContain('General interview (this session): 3.4');
	});

	test('one scored session: no line; nothing grouped: no groups and no caption', () => {
		render(TrackingSection, {
			tracking: {
				...tracking,
				sessions_compared: 0,
				timeline: [s('d', 25, 3.4, 'General interview', true)],
				improved: [],
				not_improved: [],
				new: [th('n', 'Say more', 'New this session. See area 1 below.', ['d'])]
			}
		});
		expect(screen.queryByTestId('tracking-chart')).toBeNull();
		expect(screen.getAllByTestId('tracking-group').map((g) => g.dataset.group)).toEqual(['new']);
		expect(screen.queryByTestId('progress-text')).toBeNull();
	});
});
