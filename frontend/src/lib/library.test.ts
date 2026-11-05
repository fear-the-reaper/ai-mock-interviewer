import { describe, test, expect, vi } from 'vitest';
import { ApiError } from './api';
import { makeLibrary, questionInUse, rubricInUse, sessionBlocker } from './library';

describe('library API paths', () => {
	test('uses the v3 routes', async () => {
		const api = {
			get: vi.fn<(...a: unknown[]) => Promise<unknown>>(async () => []),
			post: vi.fn<(...a: unknown[]) => Promise<unknown>>(async () => ({})),
			patch: vi.fn<(...a: unknown[]) => Promise<unknown>>(async () => ({})),
			del: vi.fn<(...a: unknown[]) => Promise<unknown>>(async () => undefined)
		};
		const lib = makeLibrary(api as never);
		await lib.listQuestions();
		await lib.createQuestion({ question: 'Q', key_points: [], tags: [] });
		await lib.updateQuestion(3, { tags: ['a'] });
		await lib.deleteQuestion(3);
		await lib.importQuestions([{ question: 'Q' }]);
		await lib.getInterview(9);
		await lib.updateInterview(9, { title: 'T' });
		await lib.updateRubric('r-1', { title: 'R', criteria: [] });
		await lib.startSession(9);
		await lib.listSessions({ interviewId: 9, limit: 5, before: 'x' });
		expect(api.get.mock.calls.map((c) => c[0])).toEqual([
			'/questions?limit=1000',
			'/interviews/9',
			'/sessions?limit=5&interview_id=9&before=x'
		]);
		expect(api.post.mock.calls.map((c) => c[0])).toEqual([
			'/questions',
			'/questions/import',
			'/sessions'
		]);
		expect(api.post.mock.calls[2][1]).toEqual({ interview_id: 9 });
		expect(api.patch.mock.calls.map((c) => c[0])).toEqual([
			'/questions/3',
			'/interviews/9',
			'/rubrics/r-1'
		]);
		expect(api.del.mock.calls.map((c) => c[0])).toEqual(['/questions/3']);
	});

	test('structured errors', () => {
		const q = new ApiError(409, 'question_in_use', {
			detail: 'question_in_use',
			interviews: [4, 5]
		});
		expect(questionInUse(q)).toEqual([4, 5]);
		expect(rubricInUse(q)).toBeNull();
		expect(
			rubricInUse(new ApiError(409, 'rubric_in_use', { detail: 'rubric_in_use', interviews: [1] }))
		).toEqual([1]);
		expect(questionInUse(new ApiError(403, 'starter content is read-only'))).toBeNull();
		expect(sessionBlocker(new ApiError(422, 'name_required'))).toBe('name_required');
		expect(sessionBlocker(new ApiError(422, 'profile_required'))).toBe('profile_required');
		expect(sessionBlocker(new ApiError(422, 'the interview has no questions'))).toBeNull();
	});
});
