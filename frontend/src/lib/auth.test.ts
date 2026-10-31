import { describe, test, expect, vi, beforeEach } from 'vitest';
import { get } from 'svelte/store';

const getSession = vi.fn();
const onAuthStateChange = vi.fn();
vi.mock('./supabase', () => ({
	supabase: () => ({ auth: { getSession, onAuthStateChange } })
}));

import type { Session } from '@supabase/supabase-js';
import { session, authReady, startAuthListener, describeSession } from './auth';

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

describe('[auth] lines (AMI-56)', () => {
	test('present or missing and the expiry, never the token', () => {
		const now = Date.parse('2026-10-31T10:00:00Z');
		const s = { access_token: 'at-fake9', expires_at: now / 1000 + 3540 } as unknown as Session;
		const line = describeSession(s, now);
		expect(line).toBe('token present, expires 2026-10-31T10:59:00.000Z (in 3540s)');
		expect(line).not.toContain('at-fake9');
		expect(describeSession(null, now)).toBe('token missing');
	});
});
