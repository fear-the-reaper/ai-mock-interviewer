import { describe, test, expect, vi } from 'vitest';

vi.mock('./api', () => ({
	api: { get: vi.fn() },
	ApiError: class ApiError extends Error {
		constructor(
			public status: number,
			public detail: string
		) {
			super(detail);
		}
	}
}));
import { ApiError } from './api';
import { DEFAULT_META, loadSessionMeta } from './sessions';

describe('loadSessionMeta', () => {
	test('reads title, persona, question 1 and the count from the v3 session snapshot', async () => {
		const get = vi.fn(async () => ({
			interview_id: 7,
			interview_snapshot: {
				title: 'General interview',
				interviewer_persona: 'Maya, a warm manager.',
				questions: [
					{ id: '1', question: ' Tell me about a challenge. ' },
					{ id: '2', question: 'Why this role?' }
				]
			}
		}));
		expect(await loadSessionMeta('s1', { get } as never)).toEqual({
			title: 'General interview',
			persona: 'Maya, a warm manager.',
			questionCount: 2,
			interviewId: 7
		});
		expect(get).toHaveBeenCalledWith('/sessions/s1');
	});

	test('loadSession normalises the v3 row for the report views', async () => {
		const { loadSession } = await import('./sessions');
		const get = vi.fn(async () => ({
			id: 's1',
			status: 'COMPLETE',
			started_at: 'a',
			ended_at: 'b',
			interview_id: 7,
			interview_snapshot: { title: 'General interview', interviewer_persona: 'Maya.' },
			rubric_snapshot: { title: 'R', criteria: [] }
		}));
		const s = await loadSession('s1', { get } as never);
		expect(get).toHaveBeenCalledWith('/sessions/s1');
		expect(s.bank_snapshot.title).toBe('General interview');
		expect(s.interview_id).toBe(7);
		expect(s.persona).toBe('Maya.');
		expect(s.tags).toEqual([]); // older snapshots have none
	});

	test('AMI-64: the snapshot’s tags come through, so the report knows the interview type', async () => {
		const { loadSession } = await import('./sessions');
		const get = vi.fn(async () => ({
			id: 's2',
			status: 'COMPLETE',
			started_at: 'a',
			ended_at: 'b',
			interview_id: 10,
			interview_snapshot: { title: 'T', tags: ['residency', 'chair-interview', 7] },
			rubric_snapshot: { title: 'R', criteria: [] }
		}));
		expect((await loadSession('s2', { get } as never)).tags).toEqual([
			'residency',
			'chair-interview'
		]);
	});

	test('never throws: auth or network errors give the default', async () => {
		const get = vi.fn(async () => {
			throw new ApiError(401, 'Unauthorized');
		});
		expect(await loadSessionMeta('s1', { get } as never)).toEqual(DEFAULT_META);
		const net = vi.fn(async () => {
			throw new TypeError('fetch failed');
		});
		expect(await loadSessionMeta('s1', { get: net } as never)).toEqual(DEFAULT_META);
	});
});
