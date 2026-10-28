import { describe, test, expect } from 'vitest';
import {
	deltasFor,
	deltaWord,
	fmtDelta,
	interviewSummary,
	linePath,
	nearestIndex,
	progressText,
	scoredPoints,
	xAt,
	yAt,
	type ChartGeom
} from './progress';
import type { Report, Rubric } from './types';

const rubric: Rubric = {
	title: 'R',
	criteria: [
		{ id: 'rel', name: 'Relevance', weight: 2, description: '' },
		{ id: 'str', name: 'Structure', weight: 1, description: '' }
	]
};
const pts = [
	{
		session_id: 'a',
		ended_at: '2026-10-20T10:00:00Z',
		overall_score: 2.0,
		criteria: { rel: 2, str: 2 }
	},
	{
		session_id: 'b',
		ended_at: '2026-10-22T10:00:00Z',
		overall_score: 2.75,
		criteria: { rel: 3, str: 2 }
	},
	{
		session_id: 'c',
		ended_at: '2026-10-24T10:00:00Z',
		overall_score: 3.4,
		criteria: { rel: 3.5, str: 3 }
	}
];
const report = (extra: Partial<Report> = {}) =>
	({
		interview_id: 'c',
		overall_score: 3.4,
		criteria: {},
		questions: [],
		analysis: { summary: 's', strengths: [], improvements: [], say_more: [], avoid_saying: [] },
		prompt_version: 'v',
		...extra
	}) as Report;

describe('deltas', () => {
	test('backend deltas win when the report has them', () => {
		const d = { overall: { vs_previous: 0.6, vs_first: 1.4 }, criteria: {} };
		expect(deltasFor(report({ deltas: d }), pts, 'c', rubric)).toBe(d);
	});
	test('otherwise the differences of the backend scores in the series', () => {
		expect(deltasFor(report(), pts, 'c', rubric)).toEqual({
			overall: { vs_previous: 0.65, vs_first: 1.4 },
			criteria: { rel: { vs_previous: 0.5, vs_first: 1.5 }, str: { vs_previous: 1, vs_first: 1 } }
		});
		expect(deltasFor(report(), pts, 'a', rubric)).toBeNull();
		expect(deltasFor(report(), pts, 'zzz', rubric)).toBeNull();
	});
	test('formatting and direction', () => {
		expect(fmtDelta(0.65)).toBe('+0.7');
		expect(fmtDelta(-0.3)).toBe('−0.3');
		expect(fmtDelta(0.01)).toBe('±0.0');
		expect(fmtDelta(null)).toBe('—');
		expect([deltaWord(0.4), deltaWord(-1), deltaWord(0), deltaWord(undefined)]).toEqual([
			'up',
			'down',
			'same',
			'unknown'
		]);
	});
});

describe('report fields', () => {
	test('interview summary and progress text from the top level or inside analysis', () => {
		expect(interviewSummary(report({ interview_summary: ' Top. ' }))).toBe('Top.');
		const r = report();
		r.analysis.interview_summary = 'Inside.';
		expect(interviewSummary(r)).toBe('Inside.');
		expect(interviewSummary(report())).toBe('');
		expect(progressText(report())).toBeNull();
	});
	test('only scored attempts are charted', () => {
		expect(
			scoredPoints([
				...pts,
				{ session_id: 'd', ended_at: null, overall_score: null, criteria: null }
			])
		).toHaveLength(3);
	});
});

describe('chart geometry', () => {
	const g: ChartGeom = {
		width: 300,
		height: 120,
		pad: { top: 10, right: 10, bottom: 10, left: 10 }
	};
	test('x spreads attempts edge to edge; y maps 1..5 bottom to top and clamps', () => {
		expect([0, 1, 2].map((i) => xAt(i, 3, g))).toEqual([10, 150, 290]);
		expect(xAt(0, 1, g)).toBe(150);
		expect(yAt(5, g)).toBe(10);
		expect(yAt(1, g)).toBe(110);
		expect(yAt(9, g)).toBe(10);
	});
	test('line path breaks at missing scores; nearest attempt for the crosshair', () => {
		expect(linePath([2, null, 4], g)).toBe('M10.0,85.0M290.0,35.0');
		expect(linePath([2, 3], g)).toBe('M10.0,85.0L290.0,60.0');
		expect(nearestIndex(200, 3, g)).toBe(1);
		expect(nearestIndex(260, 3, g)).toBe(2);
	});
});
