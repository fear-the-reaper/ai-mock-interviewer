import { describe, test, expect } from 'vitest';
import { appendPage, hasReport, historyPath, nextCursor, scoreText, statusLabel } from './history';
import type { InterviewListRow } from './types';

const r = (
	id: string,
	status: InterviewListRow['status'],
	overall?: number | null
): InterviewListRow => ({
	id,
	status,
	title: 'General interview',
	started_at: `2026-10-2${id}T10:00:00Z`,
	ended_at: null,
	overall_score: overall
});

describe('history helpers', () => {
	test('builds the keyset page path', () => {
		expect(historyPath(20)).toBe('/sessions?limit=20');
		expect(historyPath(20, '2026-10-23T10:00:00+00:00')).toBe(
			'/sessions?limit=20&before=2026-10-23T10%3A00%3A00%2B00%3A00'
		);
		expect(historyPath(5, null, { interviewId: 7 })).toBe('/sessions?limit=5&interview_id=7');
	});
	test('next cursor is the last started_at of a full page, null on a short one', () => {
		expect(nextCursor([r('3', 'COMPLETE'), r('2', 'ABORTED')], 2)).toBe('2026-10-22T10:00:00Z');
		expect(nextCursor([r('3', 'COMPLETE')], 2)).toBeNull();
		expect(nextCursor([], 2)).toBeNull();
	});
	test('appending a page drops rows already shown', () => {
		expect(
			appendPage([r('3', 'COMPLETE')], [r('3', 'COMPLETE'), r('2', 'FAILED')]).map((x) => x.id)
		).toEqual(['3', '2']);
	});
	test('reports link only for complete, cancelled and ended-early interviews', () => {
		expect(['COMPLETE', 'CANCELLED', 'ABORTED'].every((s) => hasReport(r('1', s as never)))).toBe(
			true
		);
		expect(['IN_PROGRESS', 'ANALYZING', 'FAILED'].some((s) => hasReport(r('1', s as never)))).toBe(
			false
		);
		expect(statusLabel.ABORTED).toBe('Ended early');
	});
	test('score shows only for a complete interview with a report', () => {
		expect(scoreText(r('1', 'COMPLETE', 3.4))).toBe('3.4 / 5');
		expect(scoreText(r('1', 'COMPLETE', null))).toBe('—');
		expect(scoreText(r('1', 'COMPLETE'))).toBe('—');
		expect(scoreText(r('1', 'CANCELLED', 2))).toBe('—');
	});
});
