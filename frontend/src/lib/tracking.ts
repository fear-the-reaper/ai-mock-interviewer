// "Progress across your sessions" on the report (AMI-45, docs/design/prototype/Report.dc.html).
// The backend computes `tracking` at read time; these helpers only arrange it: the score line
// over every session, and the Improved / Not improved yet / New this time groups with one dot
// per session. Reports without `tracking` (older backends) show none of it.
import type { Tracking, TrackingSession, TrackingThread } from './types';

export type GroupKey = 'improved' | 'not_improved' | 'new';

export interface TrackingItem {
	id: string;
	title: string;
	detail: string;
	/** One per session in the timeline, oldest first (this session last): true = it came up there. */
	dots: boolean[];
	dotsLabel: string;
}

export interface TrackingGroup {
	key: GroupKey;
	title: string;
	items: TrackingItem[];
}

const GROUPS: { key: GroupKey; title: string }[] = [
	{ key: 'improved', title: 'Improved' },
	{ key: 'not_improved', title: 'Not improved yet' },
	{ key: 'new', title: 'New this time' }
];

/** A dot per session in the timeline: filled where the thread came up. */
export function dotsFor(thread: TrackingThread, timeline: TrackingSession[]): boolean[] {
	const seen = new Set(thread.session_ids);
	return timeline.map((s) => seen.has(s.session_id));
}

/** The three groups in order, empty ones left out. */
export function trackingGroups(t: Tracking): TrackingGroup[] {
	return GROUPS.map(({ key, title }) => ({
		key,
		title,
		items: (t[key] ?? []).map((th) => {
			const dots = dotsFor(th, t.timeline);
			const n = dots.filter(Boolean).length;
			return {
				id: th.id,
				title: th.area,
				detail: th.detail,
				dots,
				dotsLabel: `Came up in ${n} of ${dots.length} session${dots.length === 1 ? '' : 's'}`
			};
		})
	})).filter((g) => g.items.length > 0);
}

/** "This evaluation compared today with all 5 of your earlier sessions, across 3 interviews." */
export function comparedLine(t: Tracking): string {
	const n = t.sessions_compared;
	const k = t.interviews_compared;
	if (n <= 0) return 'Your first session, so there is nothing earlier to compare it with yet.';
	const across = k > 1 ? `, across ${k} interviews` : '';
	return n === 1
		? `This evaluation compared today with your one earlier session${across}.`
		: `This evaluation compared today with all ${n} of your earlier sessions${across}.`;
}

/** "22 Oct"; this session reads "Today" when it was today, else its date. */
export function sessionLabel(s: TrackingSession, now: Date = new Date()): string {
	if (!s.ended_at) return '–';
	const d = new Date(s.ended_at);
	if (s.current && d.toDateString() === now.toDateString()) return 'Today';
	return d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' });
}

/** Whether the section has anything to show: a line needs two scored sessions. */
export function hasTracking(t: Tracking | null | undefined): t is Tracking {
	if (!t || !Array.isArray(t.timeline)) return false;
	const scored = t.timeline.filter((s) => typeof s.overall_score === 'number').length;
	return scored >= 2 || trackingGroups(t).length > 0;
}

/** Which dates to label under the line: all when there's room, else every k-th plus the ends. */
export function labelled(n: number, width: number, current: number): boolean[] {
	const room = Math.max(1, Math.floor(width / 56));
	const step = n <= room ? 1 : Math.ceil(n / room);
	return Array.from(
		{ length: n },
		(_, i) => i === 0 || i === n - 1 || i === current || (i % step === 0 && n - 1 - i >= step)
	);
}
