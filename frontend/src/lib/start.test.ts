import { describe, test, expect, vi, beforeEach } from 'vitest';

const h = vi.hoisted(() => ({ goto: vi.fn(), saveFullName: vi.fn() }));
vi.mock('$app/navigation', () => ({ goto: h.goto }));
vi.mock('$app/paths', () => ({
	resolve: (p: string, params?: Record<string, string>) =>
		params ? p.replace(/\[(\w+)\]/g, (_m, k: string) => params[k]) : p
}));
vi.mock('./profile', () => ({ saveFullName: h.saveFullName }));

import { ApiError } from './api';
import { NAME_NEEDED, startInterview } from './start';

describe('startInterview, the one start code (AMI-66)', () => {
	beforeEach(() => {
		h.goto.mockReset();
		h.saveFullName.mockReset().mockResolvedValue(undefined);
	});

	test('starts the session and opens Before you start', async () => {
		const lib = { startSession: vi.fn(async () => ({ id: 's-9' })) };
		expect(
			await startInterview(12, { returnTo: '/templates/img-residency', library: lib })
		).toEqual({
			kind: 'started'
		});
		expect(lib.startSession).toHaveBeenCalledWith(12);
		expect(h.goto).toHaveBeenCalledWith('/sessions/s-9/room');
		expect(h.saveFullName).not.toHaveBeenCalled();
	});

	test('saves the full name first when asked; name and profile blockers; other errors', async () => {
		const lib = { startSession: vi.fn(async () => ({ id: 's-9' })) };
		await startInterview(12, { fullName: 'Sam Lee', returnTo: '/x', library: lib });
		expect(h.saveFullName).toHaveBeenCalledWith('Sam Lee');

		lib.startSession.mockRejectedValueOnce(new ApiError(422, 'name_required'));
		expect(await startInterview(12, { returnTo: '/x', library: lib })).toEqual({
			kind: 'need_name',
			message: NAME_NEEDED
		});

		lib.startSession.mockRejectedValueOnce(new ApiError(422, 'profile_required'));
		expect(
			await startInterview(12, { returnTo: '/templates/img-residency', library: lib })
		).toEqual({
			kind: 'profile'
		});
		expect(h.goto).toHaveBeenLastCalledWith('/profile/complete?next=%2Ftemplates%2Fimg-residency');

		lib.startSession.mockRejectedValueOnce(new ApiError(409, 'interview has no questions'));
		expect(await startInterview(12, { returnTo: '/x', library: lib })).toEqual({
			kind: 'error',
			message: 'interview has no questions'
		});
	});
});
