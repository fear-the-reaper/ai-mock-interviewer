import { describe, test, expect, vi, beforeEach } from 'vitest';
import { get } from 'svelte/store';

const getSession = vi.fn();
const onAuthStateChange = vi.fn();
vi.mock('./supabase', () => ({
	supabase: () => ({ auth: { getSession, onAuthStateChange } })
}));

import { session, authReady, startAuthListener } from './auth';

describe('startAuthListener', () => {
	beforeEach(() => {
		session.set(null);
		authReady.set(false);
		getSession.mockReset();
		onAuthStateChange.mockReset();
	});

	test('loads the current session and marks auth ready', async () => {
		getSession.mockResolvedValue({ data: { session: { access_token: 't' } } });
		onAuthStateChange.mockReturnValue({ data: { subscription: { unsubscribe: vi.fn() } } });
		startAuthListener();
		await new Promise((r) => setTimeout(r, 0));
		expect(get(session)).toEqual({ access_token: 't' });
		expect(get(authReady)).toBe(true);
	});

	test('updates the store on auth state change and unsubscribes on cleanup', async () => {
		getSession.mockResolvedValue({ data: { session: null } });
		const unsubscribe = vi.fn();
		let handler: (e: string, s: unknown) => void = () => {};
		onAuthStateChange.mockImplementation((h: (e: string, s: unknown) => void) => {
			handler = h;
			return { data: { subscription: { unsubscribe } } };
		});
		const stop = startAuthListener();
		handler('SIGNED_IN', { access_token: 'new' });
		expect(get(session)).toEqual({ access_token: 'new' });
		stop();
		expect(unsubscribe).toHaveBeenCalled();
	});
});
