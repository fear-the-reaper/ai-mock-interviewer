import { describe, test, expect, vi, beforeEach } from 'vitest';
import { render, waitFor } from '@testing-library/svelte';
import { writable } from 'svelte/store';

const h = vi.hoisted(() => ({
	goto: vi.fn(),
	url: new URL('http://localhost/')
}));
const auth = vi.hoisted(() => ({ authReady: null as never, session: null as never }));
vi.mock('$app/navigation', () => ({ goto: h.goto }));
vi.mock('$app/state', () => ({
	page: {
		get url() {
			return h.url;
		}
	}
}));
vi.mock('$app/paths', () => ({ resolve: (p: string) => p }));
vi.mock('../lib/auth', () => auth);

import Page from './+page.svelte';

describe('/ (home)', () => {
	beforeEach(() => {
		h.goto.mockReset();
		h.url = new URL('http://localhost/');
		Object.assign(auth, { authReady: writable(true), session: writable(null) });
	});

	test('signed out goes to sign-in; signed in to Interviews', async () => {
		render(Page);
		await waitFor(() => expect(h.goto).toHaveBeenCalledWith('/login', { replace: true }));
		h.goto.mockReset();
		Object.assign(auth, { session: writable({ user: { id: 'u1' } }) });
		render(Page);
		await waitFor(() => expect(h.goto).toHaveBeenCalledWith('/interviews', { replace: true }));
	});

	test('AMI-54: an invite link on the Site URL goes on to set a password, before anything else', async () => {
		h.url = new URL('http://localhost/#access_token=at-inv&refresh_token=rt-inv&type=invite');
		Object.assign(auth, { session: writable({ user: { id: 'u1' } }) });
		render(Page);
		await waitFor(() =>
			expect(h.goto).toHaveBeenCalledWith(
				'/reset-password#access_token=at-inv&refresh_token=rt-inv&type=invite',
				{ replace: true }
			)
		);
		expect(h.goto).not.toHaveBeenCalledWith('/interviews', expect.anything());
	});
});
