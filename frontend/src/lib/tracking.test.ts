import { describe, test, expect } from 'vitest';
import {
	comparedLine,
	dotsFor,
	hasTracking,
	labelled,
	sessionLabel,
	trackingGroups
} from './tracking';
import type { Tracking, TrackingThread } from './types';

const session = (id: string, day: number, score: number | null, current = false) => ({
	session_id: id,
	ended_at: `2026-10-${day}T10:00:00Z`,
	interview_id: 1,
	title: current ? 'General interview' : `Interview ${id}`,
	overall_score: score,
	current
});
const thread = (
	id: string,
	sessions: string[],
	extra: Partial<TrackingThread> = {}
): TrackingThread => ({
	id,
	area: `Area ${id}`,
	status: 'open',
	detail: `Detail ${id}`,
	evidence: null,
	seen: sessions.length,
	of: 4,
	interviews: 1,
	session_ids: sessions,
	improvement_index: null,
	first_seen: '',
	last_seen: '',
	...extra
});
const tracking = (over: Partial<Tracking> = {}): Tracking => ({
	sessions_compared: 3,
	interviews_compared: 2,
	timeline: [
		session('a', 22, 2.6),
		session('b', 23, 2.9),
		session('c', 24, null),
		session('d', 25, 3.4, true)
	],
	improved: [thread('r', ['a', 'b'], { status: 'resolved' })],
	not_improved: [thread('o', ['a', 'b', 'd'])],
	new: [],
	...over
});

describe('progress across sessions', () => {
	test('a dot per session, oldest first, today last; filled where the area came up', () => {
		const t = tracking();
		expect(dotsFor(t.not_improved[0], t.timeline)).toEqual([true, true, false, true]);
		expect(dotsFor(thread('x', ['zz']), t.timeline)).toEqual([false, false, false, false]);
	});

	test('groups in order Improved, Not improved yet, New this time; empty groups hidden', () => {
		const g = trackingGroups(tracking());
		expect(g.map((x) => `${x.title} ${x.items.length}`)).toEqual([
			'Improved 1',
			'Not improved yet 1'
		]);
		expect(g[1].items[0]).toEqual({
			id: 'o',
			title: 'Area o',
			detail: 'Detail o',
			dots: [true, true, false, true],
			dotsLabel: 'Came up in 3 of 4 sessions'
		});
		const all = trackingGroups(tracking({ new: [thread('n', ['d'])] }));
		expect(all.map((x) => x.key)).toEqual(['improved', 'not_improved', 'new']);
		expect(trackingGroups(tracking({ improved: [], not_improved: [] }))).toEqual([]);
	});

	test('the comparison line counts earlier sessions and interviews', () => {
		expect(comparedLine(tracking({ sessions_compared: 5, interviews_compared: 3 }))).toBe(
			'This evaluation compared today with all 5 of your earlier sessions, across 3 interviews.'
		);
		expect(comparedLine(tracking({ sessions_compared: 1, interviews_compared: 1 }))).toBe(
			'This evaluation compared today with your one earlier session.'
		);
		expect(comparedLine(tracking({ sessions_compared: 0, interviews_compared: 1 }))).toMatch(
			/first session/
		);
	});

	test('fallbacks: no tracking, one session and nothing to group hide the section', () => {
		expect(hasTracking(undefined)).toBe(false);
		expect(hasTracking(null)).toBe(false);
		expect(hasTracking(tracking())).toBe(true);
		const lone = tracking({
			sessions_compared: 0,
			timeline: [session('d', 25, 3.4, true)],
			improved: [],
			not_improved: []
		});
		expect(hasTracking(lone)).toBe(false);
		// a first session with new areas still shows them
		expect(hasTracking({ ...lone, new: [thread('n', ['d'])] })).toBe(true);
	});

	test('date labels: "Today" only for this session on its own day; thinning keeps the ends', () => {
		const today = session('d', 25, 3.4, true);
		expect(sessionLabel(today, new Date('2026-10-25T18:00:00Z'))).toBe('Today');
		expect(sessionLabel(today, new Date('2026-10-28T18:00:00Z'))).toBe('25 Oct');
		expect(sessionLabel(session('a', 22, 2.6))).toBe('22 Oct');
		expect(labelled(4, 800, 3)).toEqual([true, true, true, true]);
		const thin = labelled(20, 300, 19);
		expect(thin[0]).toBe(true);
		expect(thin[19]).toBe(true);
		expect(thin.filter(Boolean).length).toBeLessThan(8);
	});
});
