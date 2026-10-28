import { describe, test, expect, vi } from 'vitest';
import { makeApi, ApiError, errorText } from './api';

function fakeFetch(status: number, body: unknown) {
	return vi.fn<(url: string, init?: RequestInit) => Promise<Response>>(async () => {
		return {
			ok: status >= 200 && status < 300,
			status,
			statusText: 'STATUS',
			json: async () => body
		} as unknown as Response;
	});
}

describe('makeApi', () => {
	test('prefixes /api, adds bearer token and JSON headers', async () => {
		const f = fakeFetch(200, { id: 'abc' });
		const api = makeApi('http://localhost:8000', async () => 'tok', f as unknown as typeof fetch);
		const out = await api.post<{ id: string }>('/interviews', { bank_id: 'b', rubric_id: 'r' });
		expect(out).toEqual({ id: 'abc' });
		const [url, init] = f.mock.calls[0];
		expect(url).toBe('http://localhost:8000/api/interviews');
		expect(init?.method).toBe('POST');
		expect((init?.headers as Record<string, string>)['Authorization']).toBe('Bearer tok');
		expect((init?.headers as Record<string, string>)['Content-Type']).toBe('application/json');
		expect(init?.body).toBe(JSON.stringify({ bank_id: 'b', rubric_id: 'r' }));
	});

	test('omits Authorization when there is no session', async () => {
		const f = fakeFetch(200, []);
		const api = makeApi('http://x', async () => null, f as unknown as typeof fetch);
		await api.get('/questions');
		const [, init] = f.mock.calls[0];
		expect((init?.headers as Record<string, string>)['Authorization']).toBeUndefined();
	});

	test('throws ApiError with backend detail on non-2xx', async () => {
		const f = fakeFetch(404, { detail: 'report not ready' });
		const api = makeApi('http://x', async () => 'tok', f as unknown as typeof fetch);
		await expect(api.get('/interviews/1/report')).rejects.toMatchObject({
			status: 404,
			detail: 'report not ready'
		});
		await expect(api.get('/interviews/1/report')).rejects.toBeInstanceOf(ApiError);
	});

	test('falls back to statusText when the error body is not JSON', async () => {
		const f = vi.fn(async () => ({
			ok: false,
			status: 500,
			statusText: 'Internal Server Error',
			json: async () => {
				throw new Error('not json');
			}
		})) as unknown as typeof fetch;
		const api = makeApi('http://x', async () => null, f);
		await expect(api.get('/questions')).rejects.toMatchObject({ detail: 'Internal Server Error' });
	});

	test('returns undefined for 204', async () => {
		const f = fakeFetch(204, null);
		const api = makeApi('http://x', async () => 'tok', f as unknown as typeof fetch);
		await expect(api.del('/questions/1')).resolves.toBeUndefined();
	});
});

describe('errorText', () => {
	test('the backend detail, the first 422 validation message, or the error message', () => {
		expect(errorText(new ApiError(409, 'question_in_use'))).toBe('question_in_use');
		expect(
			errorText(
				new ApiError(422, 'Unprocessable Entity', {
					detail: [{ msg: 'Value error, at most 8 key points' }, { msg: 'other' }]
				})
			)
		).toBe('at most 8 key points');
		expect(errorText(new Error('offline'))).toBe('offline');
	});
});
